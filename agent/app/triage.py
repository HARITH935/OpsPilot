"""Triage (Part B §B5.2): how bad, which services, and does this alert belong to an incident already open?

Plain rules, no LLM. Severity comes from what the alert's top signals say about customers, not from how far the score
is above its line: that ratio isn't calibrated (in 8.5's graded run it ran from 1× to 44,000× for faults of similar
weight), while "requests are failing" vs "the CPU is busy" is something a person on call reads the same way every time.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from app.state import Alert, IncidentState, Severity, TimelineEntry

DEDUP_WINDOW = timedelta(minutes=5)  # §B5.2: alerts within 5 min of an open incident's latest one join it

# Features of ml/anomaly-detector/features.yaml, by what they say about customers
FAILING = frozenset(  # requests or orders are failing right now → SEV1
    {
        "error_share_5xx",
        "error_share_4xx",  # the gateway's 401/403s: logins or tokens broken (C10)
        "orders_cancelled_per_min",
        "provider_failed_per_s",
        "breakers_open",  # a circuit breaker is open: calls are refused without trying
    }
)
DEGRADED = frozenset(  # slower, or a part is crashing or falling behind → SEV2
    {
        "latency_p95_s",
        "latency_p99_s",
        "order_list_p95_s",
        "saga_p95_s",
        "consumer_lag",
        "outbox_backlog",
        "db_wait_s",
        "restarts",
        "redis_errors_per_s",
        "cache_errors_per_s",
        "rate_limited_per_s",
    }
)
# everything else (cpu_cores, memory_bytes, heap_bytes, gc_share, pods_ready, requests_per_s, db_connections_active,
# cache_hit_share, provider_calls_per_s) is about resources or load → SEV3
MANY_SERVICES = 3  # this many services alarming at once is at least SEV2: the trouble is spreading

_LEVEL: dict[Severity, int] = {"SEV1": 1, "SEV2": 2, "SEV3": 3}


def signal_severity(feature: str) -> Severity:
    if feature in FAILING:
        return "SEV1"
    if feature in DEGRADED:
        return "SEV2"
    return "SEV3"


def severity(alerts: Iterable[Alert]) -> Severity:
    """The worst any alert's top signals say; at least SEV2 once MANY_SERVICES services are alarming."""
    alerts = list(alerts)
    worst: Severity = "SEV3"
    for alert in alerts:
        for signal in alert.payload.top_signals:
            level = signal_severity(signal.feature)
            if _LEVEL[level] < _LEVEL[worst]:
                worst = level
    if len(affected_services(alerts)) >= MANY_SERVICES and worst == "SEV3":
        worst = "SEV2"
    return worst


def affected_services(alerts: Iterable[Alert]) -> list[str]:
    """Each alarming service once, in the order they first alarmed."""
    return list(dict.fromkeys(a.payload.service for a in sorted(alerts, key=lambda a: a.occurred_at)))


def joins(alert: Alert, first_alert_at: datetime, last_alert_at: datetime) -> bool:
    """Does this alert belong to an incident whose alerts span first_alert_at … last_alert_at? Yes if it is within
    DEDUP_WINDOW of that span, from any service: one fault often makes several services alarm (C11 in 8.5:
    order-service and api-gateway in the same poll), and the investigation needs them together to find the cause.
    Event time, not arrival time, so a replay decides the same. (store.PostgresStore asks the same in SQL.)"""
    return first_alert_at - DEDUP_WINDOW <= alert.occurred_at <= last_alert_at + DEDUP_WINDOW


def triage(state: IncidentState) -> dict[str, object]:
    """The graph's first node. Runs once per alert of the incident (the first one, and each that joins later), and
    each time derives severity and services from all alerts so far, so the answer doesn't depend on arrival order."""
    alerts = state.alerts
    newest = alerts[-1]
    level = severity(alerts)
    services = affected_services(alerts)
    if state.settled_at is not None and (state.look_at is None or state.settled_at > state.look_at):
        # 9.10: no new alert, the wait before a look is over (investigation.due_at)
        since = state.look_at or min(a.payload.window_end for a in alerts)
        waited = round((state.settled_at - since).total_seconds() / 60, 1)
        after = f"look {state.looks}, with an alarm since" if state.look_at else "the first alarm"
        summary = f"{waited:g} min after {after}: time to look ({len(alerts)} alerts, {level})"
    elif len(alerts) == 1:
        summary = (
            f"{level}: {newest.payload.service} alarmed ({', '.join(s.feature for s in newest.payload.top_signals)})"
        )
    else:
        summary = (
            f"{newest.payload.service} alarmed too ({len(alerts)} alerts); now {level}, services: {', '.join(services)}"
        )
    return {
        "alert": alerts[0].model_dump(mode="json", by_alias=True),
        "severity": level,
        "affected_services": services,
        "step_count": 1,  # added up by the reducer (state.add_steps)
        "timeline": [TimelineEntry(at=datetime.now(UTC), step="triage", summary=summary)],
    }
