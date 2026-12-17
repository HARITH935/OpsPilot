"""The loki tool server (Part B §B5.3, step 9.2): LogQL over a window, and a service's most frequent errors. Read-only.
    LOKI_URL=http://... python -m mcp_servers.loki

The shop's logs reach Loki through the OpenTelemetry Collector (step 6.2): `service_name` is a label, and what the
Java agent sent with each line (severity_text, trace_id, exception_type, ...) is "structured metadata" that Loki
hands back next to the label, so each line says its level and trace without parsing the text.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import (
    Answer,
    Http,
    Name,
    ToolError,
    UrlHttp,
    When,
    clip,
    is_lab,
    iso,
    json_of,
    parse_time,
    recording_http,
    reply,
    setup_logging,
    unlabelled,
    utc_now,
)
from mcp_servers.promdata import Series, series_of

VOLATILE = ("start", "end")
SCAN = 500  # lines top_errors reads at most: Loki's newest, enough to see which errors repeat
LEVEL_KEYS = ("severity_text", "detected_level", "level")  # the OTel name first; Loki's own guess as a fallback
ERRORISH = "(?i)(error|warn.*|fatal|critical)"
LogQL = Annotated[
    str,
    Field(
        min_length=1,
        max_length=2000,
        description='LogQL, e.g. {service_name="payment-service"} |= "timeout"',
    ),
]


class Line(BaseModel):
    model_config = ConfigDict(frozen=True)

    time: str
    service: str | None
    level: str | None
    message: str
    exception: str | None = None  # "type: message" when the line carried an exception
    trace_id: str | None = None


class Logs(Answer):
    query: str
    start: str
    end: str
    lines: list[Line] = Field(default_factory=list)  # newest first
    series: list[Series] = Field(default_factory=list)  # for metric queries (count_over_time, rate, ...)


class ErrorGroup(BaseModel):
    model_config = ConfigDict(frozen=True)

    pattern: str  # the message with numbers and ids replaced by "#": lines that differ only there count together
    level: str | None
    count: int
    first: str
    last: str
    example: str
    exception: str | None = None
    trace_id: str | None = None  # of the newest line: a trace to open with jaeger's get_trace


class TopErrors(Answer):
    service: str
    start: str
    end: str
    scanned: int  # lines read
    capped: bool  # True if there were more than SCAN: counts are then of the newest SCAN lines only
    groups: list[ErrorGroup]


def build(http: Http, clock: Callable[[], datetime] = utc_now) -> MCPServer:
    server = MCPServer(
        "loki",
        instructions="Read-only access to the shop's logs in Loki. Services are the label service_name "
        "(api-gateway, order-service, inventory-service, payment-service). Answers are compact JSON, at most 4 KB.",
    )

    @server.tool()
    def query_logql(
        query: LogQL,
        minutes: Annotated[int, Field(ge=1, le=360, description="how far back from `end`")] = 15,
        limit: Annotated[int, Field(ge=1, le=200, description="most lines to return")] = 30,
        end: When | None = None,
    ) -> CallToolResult:
        """Run a LogQL query over a window ending at `end` (default: now). Log queries give lines, newest first;
        metric queries (count_over_time, rate, ...) give series."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        data = _query_range(http, query, start, stop, limit)
        if data.get("resultType") == "streams":
            answer = Logs(query=query, start=iso(start), end=iso(stop), lines=[e.line for e in _entries(data)])
        else:
            answer = Logs(query=query, start=iso(start), end=iso(stop), series=series_of(data))
        return reply(answer, "lines" if answer.lines else "series")

    @server.tool()
    def top_errors(
        service: Name,
        minutes: Annotated[int, Field(ge=1, le=360)] = 15,
        limit: Annotated[int, Field(ge=1, le=30, description="most groups to return")] = 10,
        end: When | None = None,
    ) -> CallToolResult:
        """A service's error and warning lines grouped by message pattern, the most frequent first."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        # `service` is a checked Name (letters, digits, "-", "."), so it can't close the quotes and change the query
        query = f'{{service_name="{service}"}} | severity_text=~"{ERRORISH}" or detected_level=~"{ERRORISH}"'
        data = _query_range(http, query, start, stop, SCAN)
        entries = _entries(data)
        groups = _group(entries)[:limit]
        answer = TopErrors(
            service=service,
            start=iso(start),
            end=iso(stop),
            scanned=len(entries),
            capped=_lines_in(data) >= SCAN,  # what Loki sent, before the lab's lines were left out
            groups=groups,
        )
        return reply(answer, "groups")

    return server


def _query_range(http: Http, query: str, start: datetime, stop: datetime, limit: int) -> dict[str, Any]:
    params = {
        "query": query,
        "start": str(_ns(start)),
        "end": str(_ns(stop)),
        "limit": str(limit),
        "direction": "backward",  # newest first, so `limit` keeps the newest
    }
    body = json_of(http.get("/loki/api/v1/query_range", params), "Loki")
    if body.get("status") != "success":
        raise ToolError(f"Loki: {clip(str(body), 300)}")
    return dict(body.get("data") or {})


def _ns(when: datetime) -> int:
    return int(when.timestamp()) * 1_000_000_000  # Loki counts in nanoseconds


@dataclass(frozen=True)
class _Entry:
    line: Line
    pattern: str  # what top_errors groups by


def _lines_in(data: dict[str, Any]) -> int:
    return sum(len(stream.get("values") or []) for stream in data.get("result") or [])


def _entries(data: dict[str, Any]) -> list[_Entry]:
    """Every line of every stream, newest first. A stream is one set of labels + metadata: with a trace_id in the
    metadata nearly every line is its own stream, so lines are merged and sorted again. A line in which the lab speaks
    ("CHAOS: …") is left out; a lab name in a line's exception becomes "[hidden]" (common.LAB)."""
    found: list[tuple[int, _Entry]] = []
    for stream in data.get("result") or []:
        labels: dict[str, str] = stream.get("stream") or {}
        level = next((labels[k] for k in LEVEL_KEYS if labels.get(k)), None)
        exception = unlabelled(_exception(labels))
        for at, text, *_ in stream.get("values") or []:
            if is_lab(text):
                continue
            line = Line(
                time=iso(datetime.fromtimestamp(int(at) / 1e9, UTC)),
                service=labels.get("service_name"),
                level=level.lower() if level else None,
                message=clip(text, 300),
                exception=exception,
                trace_id=labels.get("trace_id") or None,
            )
            found.append((int(at), _Entry(line, _pattern(exception, text))))
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _, entry in found]


def _exception(labels: dict[str, str]) -> str | None:
    kind, message = labels.get("exception_type"), labels.get("exception_message")
    if not kind and not message:
        return None
    return clip(": ".join(part for part in (kind, message) if part), 200)


_VARYING = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"  # uuids (order ids, event ids)
    r"|\b[0-9a-f]{16,}\b"  # trace / span ids
    r"|\d+(\.\d+)?",  # numbers (ms, counts, ports)
    re.IGNORECASE,
)


def _pattern(exception: str | None, text: str) -> str:
    return clip(_VARYING.sub("#", f"{exception.split(':')[0]}: {text}" if exception else text), 160)


def _group(entries: list[_Entry]) -> list[ErrorGroup]:
    """Entries (newest first) → one group per pattern, the most frequent first; ties: the most recent first."""
    groups: dict[str, list[Line]] = {}
    for entry in entries:
        groups.setdefault(entry.pattern, []).append(entry.line)
    result = [
        ErrorGroup(
            pattern=pattern,
            level=lines[0].level,
            count=len(lines),
            first=lines[-1].time,
            last=lines[0].time,
            example=clip(lines[0].message, 300),
            exception=lines[0].exception,
            trace_id=next((line.trace_id for line in lines if line.trace_id), None),
        )
        for pattern, lines in groups.items()
    ]
    result.sort(key=lambda g: g.last, reverse=True)  # the most recent first ...
    result.sort(key=lambda g: g.count, reverse=True)  # ... then the most frequent: a stable sort keeps ties in order
    return result


def main(env: Mapping[str, str] = os.environ) -> None:
    setup_logging()
    http = recording_http(UrlHttp(env["LOKI_URL"], "Loki"), "loki", env)
    build(http).run()


if __name__ == "__main__":
    main()
