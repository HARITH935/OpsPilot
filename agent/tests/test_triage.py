from datetime import timedelta

import pytest
from conftest import T0, make_alert

from app.triage import DEDUP_WINDOW, affected_services, joins, severity, signal_severity


@pytest.mark.parametrize(
    ("feature", "expected"),
    [
        ("error_share_5xx", "SEV1"),
        ("error_share_4xx", "SEV1"),
        ("orders_cancelled_per_min", "SEV1"),
        ("provider_failed_per_s", "SEV1"),
        ("breakers_open", "SEV1"),
        ("latency_p95_s", "SEV2"),
        ("saga_p95_s", "SEV2"),
        ("restarts", "SEV2"),
        ("consumer_lag", "SEV2"),
        ("redis_errors_per_s", "SEV2"),
        ("cpu_cores", "SEV3"),
        ("memory_bytes", "SEV3"),
        ("pods_ready", "SEV3"),
        ("a_feature_the_detector_adds_later", "SEV3"),
    ],
)
def test_each_signal_has_a_severity(feature: str, expected: str) -> None:
    assert signal_severity(feature) == expected


def test_the_worst_signal_of_any_alert_decides() -> None:
    quiet = make_alert("a", "order-service", ("cpu_cores", "memory_bytes"))
    slow = make_alert("b", "api-gateway", ("cpu_cores", "latency_p99_s"))
    failing = make_alert("c", "payment-service", ("memory_bytes", "provider_failed_per_s"))
    assert severity([quiet]) == "SEV3"
    assert severity([quiet, slow]) == "SEV2"
    assert severity([quiet, slow, failing]) == "SEV1"
    assert severity([failing, quiet]) == "SEV1"  # order doesn't matter


def test_three_services_alarming_is_at_least_sev2() -> None:
    three = [make_alert(str(i), s) for i, s in enumerate(["order-service", "api-gateway", "payment-service"])]
    assert severity(three[:2]) == "SEV3"
    assert severity(three) == "SEV2"
    three_failing = [*three, make_alert("x", "order-service", ("error_share_5xx",))]
    assert severity(three_failing) == "SEV1"  # raises to SEV2, never lowers


def test_affected_services_once_each_in_the_order_they_alarmed() -> None:
    alerts = [
        make_alert("3", "order-service", at=timedelta(seconds=30)),
        make_alert("1", "api-gateway", at=timedelta(seconds=0)),
        make_alert("2", "order-service", at=timedelta(seconds=15)),
    ]
    assert affected_services(alerts) == ["api-gateway", "order-service"]


def test_joins_within_five_minutes_of_the_span() -> None:
    first, last = T0, T0 + timedelta(minutes=2)
    assert joins(make_alert("a", at=last + DEDUP_WINDOW), first, last)  # exactly 5 min after the latest: in
    assert not joins(make_alert("b", at=last + DEDUP_WINDOW + timedelta(seconds=1)), first, last)
    assert joins(make_alert("c", at=first - DEDUP_WINDOW), first, last)  # late delivery of an earlier alarm: in
    assert not joins(make_alert("d", at=first - DEDUP_WINDOW - timedelta(seconds=1)), first, last)
    assert joins(make_alert("e", at=T0 + timedelta(minutes=1)), first, last)  # inside the span
