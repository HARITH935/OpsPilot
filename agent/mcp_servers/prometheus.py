"""The prometheus tool server (Part B §B5.3, step 9.2): PromQL at a moment or over a window, and the alerts Prometheus
holds. Read-only. The agent starts it as a child process and speaks MCP with it over stdin/stdout:
    PROMETHEUS_URL=http://... python -m mcp_servers.prometheus
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import (
    Answer,
    Fetched,
    Http,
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
from mcp_servers.promdata import Series, series_of

VOLATILE = ("time", "start", "end")  # request parameters that "now" decides: not matched when replaying
PromQL = Annotated[
    str,
    Field(
        min_length=1,
        max_length=2000,
        description='PromQL, e.g. sum by (job) (rate(http_server_requests_seconds_count{status=~"5.."}[1m]))',
    ),
]


class Instant(Answer):
    query: str
    at: str
    series: list[Series]


class Window(Answer):
    query: str
    start: str
    end: str
    step_seconds: int
    series: list[Series]


class Alert(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    state: str  # firing, or pending (its condition holds, its "for" hasn't passed yet)
    severity: str | None
    labels: dict[str, str]
    summary: str | None
    active_at: str | None
    value: str | None


class Alerts(Answer):
    alerts: list[Alert]


def build(http: Http, clock: Callable[[], datetime] = utc_now) -> MCPServer:
    """The server with its three tools, on any Http: the real Prometheus, or recorded answers in tests."""
    server = MCPServer(
        "prometheus",
        instructions="Read-only access to the cluster's Prometheus (metrics every 15 s). Answers are compact JSON, "
        "at most 4 KB; 'omitted' counts series left out to stay within that.",
    )

    @server.tool()
    def query_promql(query: PromQL, at: When | None = None) -> CallToolResult:
        """Evaluate a PromQL query at one moment (default: now). Series come biggest value first."""
        when = parse_time(at) if at else clock()
        data = _data(http.get("/api/v1/query", {"query": query, "time": _unix(when)}))
        return reply(Instant(query=query, at=iso(when), series=series_of(data)), "series")

    @server.tool()
    def query_range(
        query: PromQL,
        minutes: Annotated[int, Field(ge=1, le=60, description="how far back from `end`")] = 15,
        step_seconds: Annotated[int, Field(ge=15, le=300)] = 15,
        end: When | None = None,
    ) -> CallToolResult:
        """Evaluate a PromQL query over a window ending at `end` (default: now). Each series gives its last value,
        min, max, number of points and up to 12 samples spread over the window."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        params = {"query": query, "start": _unix(start), "end": _unix(stop), "step": str(step_seconds)}
        data = _data(http.get("/api/v1/query_range", params))
        answer = Window(query=query, start=iso(start), end=iso(stop), step_seconds=step_seconds, series=series_of(data))
        return reply(answer, "series")

    @server.tool()
    def list_alerts() -> CallToolResult:
        """The alerts Prometheus holds now (firing first): our SLO rules and the stack's own."""
        data = _data(http.get("/api/v1/alerts"))
        alerts = [_alert(a) for a in data.get("alerts") or []]
        alerts.sort(key=lambda a: (a.state != "firing", a.active_at or ""))
        return reply(Alerts(alerts=alerts), "alerts")

    return server


def _data(fetched: Fetched) -> dict[str, Any]:
    body = json_of(fetched, "Prometheus")
    if body.get("status") != "success":
        raise ToolError(f"Prometheus: {clip(str(body.get('error', body)), 300)}")
    return dict(body.get("data") or {})


def _unix(when: datetime) -> str:
    return f"{when.timestamp():.3f}"


def _alert(raw: dict[str, Any]) -> Alert:
    labels = dict(raw.get("labels") or {})
    annotations = raw.get("annotations") or {}
    summary = annotations.get("summary") or annotations.get("description")
    return Alert(
        name=labels.pop("alertname", "?"),
        state=str(raw.get("state", "?")),
        severity=labels.pop("severity", None),
        labels={key: clip(value, 80) for key, value in labels.items()},
        summary=clip(summary, 200) if summary else None,
        active_at=raw.get("activeAt"),
        value=raw.get("value"),
    )


def main(env: Mapping[str, str] = os.environ) -> None:
    setup_logging()
    http = recording_http(UrlHttp(env["PROMETHEUS_URL"], "Prometheus"), "prometheus", env)
    build(http).run()  # stdio: one agent, one child process


if __name__ == "__main__":
    main()
