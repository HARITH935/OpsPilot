"""The shop's health right now, for the dashboard's Overview (Part B §B5.6 `serviceHealth`, step 12.2).

Three PromQL questions and Jaeger's service links, asked straight to Prometheus and Jaeger over HTTP: the same queries
the investigation uses for its SLO evidence (app/investigation.py), so the dashboard and the agent never disagree about
what "failing" means. Not the MCP tool servers: those start per alert, and the dashboard asks every few seconds.

`None` is "no data", not 0: a service nobody called in the window has no error share (0 / 0: Prometheus says NaN).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from app.investigation import WINDOW_MIN, slo_queries
from mcp_servers.common import Http, UrlHttp, json_of


@dataclass(frozen=True)
class ServiceRow:
    name: str
    requests_per_second: float | None
    error_share: float | None
    p95_seconds: float | None


@dataclass(frozen=True)
class LinkRow:
    caller: str
    callee: str
    calls: int


@dataclass(frozen=True)
class Health:
    services: list[ServiceRow]
    links: list[LinkRow]


class HealthUnavailable(Exception):
    """Prometheus or Jaeger didn't answer: the message is safe to show a visitor (no address in it)."""


class HealthReader(Protocol):
    def read(self) -> Health: ...


class PrometheusHealth:
    def __init__(
        self,
        prometheus: Http,
        jaeger: Http | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        window: str = "5m",
    ) -> None:
        """`window`: the span each rate is taken over (the dashboard's 5 min; the recovery check's shorter one).
        Without `jaeger` there are no links (the recovery check needs only the numbers)."""
        self._prometheus = prometheus
        self._jaeger = jaeger
        self._clock = clock
        self._queries = slo_queries(window)

    def read(self) -> Health:
        now = self._clock()
        try:
            requests_q, errors_q, latency_q = self._queries
            requests = self._by_job(requests_q, now)
            errors = self._by_job(errors_q, now)
            latency = self._by_job(latency_q, now)
            links = self._links(now)
        except Exception as e:  # ToolError (down, 5xx, not JSON) or a body of the wrong shape: one answer for all
            raise HealthUnavailable(f"service health is unavailable ({type(e).__name__})") from e
        # A service that appears in the links but has no metrics (it emits no traces, or no traffic yet) still counts
        names = sorted(
            set(requests) | set(errors) | set(latency) | {n for link in links for n in (link.caller, link.callee)}
        )
        return Health(
            services=[ServiceRow(n, requests.get(n), errors.get(n), latency.get(n)) for n in names],
            links=links,
        )

    def _by_job(self, query: str, at: datetime) -> dict[str, float | None]:
        body = json_of(
            self._prometheus.get("/api/v1/query", {"query": query, "time": f"{at.timestamp():.3f}"}), "Prometheus"
        )
        if body.get("status") != "success":
            raise ValueError("Prometheus did not answer with success")
        out: dict[str, float | None] = {}
        for item in body["data"]["result"]:
            value = float(item["value"][1])
            out[item["metric"]["job"]] = value if math.isfinite(value) else None  # NaN: no traffic in the window
        return out

    def _links(self, at: datetime) -> list[LinkRow]:
        if self._jaeger is None:
            return []
        params = {"endTs": str(int(at.timestamp() * 1000)), "lookback": str(WINDOW_MIN * 60_000)}  # milliseconds
        body = json_of(self._jaeger.get("/api/dependencies", params), "Jaeger")
        if body.get("errors"):
            raise ValueError(f"Jaeger: {json.dumps(body['errors'])[:200]}")
        return [LinkRow(d["parent"], d["child"], int(d.get("callCount", 0))) for d in body.get("data") or []]


def health_from_env(env: Mapping[str, str]) -> HealthReader | None:
    """Real Prometheus and Jaeger if the pod has both addresses (the chart sets them); else no live health."""
    if not env.get("PROMETHEUS_URL") or not env.get("JAEGER_URL"):
        return None
    return PrometheusHealth(UrlHttp(env["PROMETHEUS_URL"], "Prometheus"), UrlHttp(env["JAEGER_URL"], "Jaeger"))
