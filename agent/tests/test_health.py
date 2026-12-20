"""The live service health (12.2): Prometheus' three questions and Jaeger's links, behind a fake HTTP."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest

from app.health import HealthUnavailable, PrometheusHealth, health_from_env
from app.investigation import REQUESTS, SLO_ERRORS, SLO_LATENCY
from mcp_servers.common import Fetched

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


class FakeHttp:
    def __init__(self, answers: Mapping[str, Any] | None = None, status: int = 200) -> None:
        self.answers = dict(answers or {})
        self.status = status
        self.asked: list[tuple[str, dict[str, str]]] = []

    def get(self, path: str, params: Mapping[str, str] | None = None, *, timeout: float = 0) -> Fetched:
        params = dict(params or {})
        self.asked.append((path, params))
        body = self.answers.get(params.get("query", path), {})
        return Fetched(self.status, body if isinstance(body, str) else json.dumps(body))


def vector(**by_job: str) -> dict[str, Any]:
    result = [{"metric": {"job": j.replace("_", "-")}, "value": [1.0, v]} for j, v in by_job.items()]
    return {"status": "success", "data": {"result": result}}


def prometheus(**changes: Any) -> FakeHttp:
    answers = {
        REQUESTS: vector(order_service="12.5", api_gateway="20"),
        SLO_ERRORS: vector(order_service="0.02", api_gateway="NaN"),  # nobody got an answer: 0 / 0
        SLO_LATENCY: vector(order_service="0.31"),
    } | changes
    return FakeHttp(answers)


def jaeger(*edges: tuple[str, str, int]) -> FakeHttp:
    data = [{"parent": p, "child": c, "callCount": n} for p, c, n in edges]
    return FakeHttp({"/api/dependencies": {"data": data, "errors": None}})


def reader(prom: FakeHttp, jae: FakeHttp) -> PrometheusHealth:
    return PrometheusHealth(prom, jae, clock=lambda: NOW)


def test_a_service_with_no_traffic_has_no_error_share_not_zero() -> None:
    health = reader(prometheus(), jaeger(("api-gateway", "order-service", 900))).read()
    by_name = {s.name: s for s in health.services}
    assert by_name["order-service"].error_share == 0.02 and by_name["order-service"].p95_seconds == 0.31
    assert by_name["api-gateway"].requests_per_second == 20.0
    assert by_name["api-gateway"].error_share is None  # NaN: "no data", never 0 %
    assert by_name["api-gateway"].p95_seconds is None  # not answered at all
    assert [(link.caller, link.callee, link.calls) for link in health.links] == [("api-gateway", "order-service", 900)]


def test_a_service_only_seen_in_the_links_is_listed_with_no_numbers() -> None:
    health = reader(prometheus(), jaeger(("order-service", "payment-service", 5))).read()
    payment = next(s for s in health.services if s.name == "payment-service")
    assert (payment.requests_per_second, payment.error_share, payment.p95_seconds) == (None, None, None)
    assert [s.name for s in health.services] == sorted(s.name for s in health.services)


def test_it_asks_the_same_questions_as_the_investigation() -> None:
    prom, jae = prometheus(), jaeger()
    reader(prom, jae).read()
    assert {params["query"] for _, params in prom.asked} == {REQUESTS, SLO_ERRORS, SLO_LATENCY}
    assert all(params["time"] == f"{NOW.timestamp():.3f}" for _, params in prom.asked)
    [(path, params)] = jae.asked
    assert path == "/api/dependencies" and params["endTs"] == str(int(NOW.timestamp() * 1000))


@pytest.mark.parametrize(
    ("prom", "jae"),
    [
        (FakeHttp(status=503), jaeger()),  # Prometheus is down
        (prometheus(**{REQUESTS: "not json"}), jaeger()),
        (prometheus(**{SLO_ERRORS: {"status": "error"}}), jaeger()),
        (prometheus(), FakeHttp(status=500)),  # Jaeger is down
        (prometheus(), FakeHttp({"/api/dependencies": {"errors": [{"msg": "boom"}]}})),
    ],
)
def test_any_failure_is_one_safe_message(prom: FakeHttp, jae: FakeHttp) -> None:
    with pytest.raises(HealthUnavailable, match=r"^service health is unavailable \(\w+\)$"):
        reader(prom, jae).read()


def test_from_env_needs_both_addresses() -> None:
    assert health_from_env({}) is None
    assert health_from_env({"PROMETHEUS_URL": "http://p:9090"}) is None
    assert isinstance(
        health_from_env({"PROMETHEUS_URL": "http://p:9090", "JAEGER_URL": "http://j:16686"}), PrometheusHealth
    )


def test_the_recovery_checks_reader_asks_over_2_minutes_and_needs_no_jaeger() -> None:
    """ADR 0032 addendum: a rollback ends C05's errors, but a 5-min rate would show them for 5 more minutes."""
    from app.investigation import slo_queries
    from app.recovery import health_from_env as recovery_health

    prom = FakeHttp({q: vector(order_service="0") for q in slo_queries("2m")})
    health = PrometheusHealth(prom, None, clock=lambda: NOW, window="2m").read()
    asked = {params["query"] for _, params in prom.asked}
    assert asked == set(slo_queries("2m")) and all("[2m]" in q and "[5m]" not in q for q in asked)
    assert health.links == [] and [s.name for s in health.services] == ["order-service"]
    assert recovery_health({}) is None  # no Prometheus: the check says "no service health here"
    built = recovery_health({"PROMETHEUS_URL": "http://p:9090"})  # Jaeger not needed
    assert isinstance(built, PrometheusHealth) and built._queries == slo_queries("2m")
