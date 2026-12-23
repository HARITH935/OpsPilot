"""Every metric now against before the trouble (step 9.10, ADR 0039).

Until 9.10 the metrics specialist showed each metric once, at the alarm's moment. "CPU 1.04 cores" or "all 4 pods
ready" says nothing without its normal, and in the graded runs the fact that decided the cause was often there but
unreadable, or not asked for at all (a pool's size, a listener's time per message, Redis' pods).

Each `Measure` is one PromQL query for every service at once. `asked()` turns it into a query with two groups of
series, labelled when="now" and when="before": the value at the alarm's moment, and the **median** over the 10 minutes
of `signals.band_end` (they end 5 minutes before the first alarm). The median, not the average: a pod's start inside
those minutes doesn't move it. One tool call per measure, asked at the alarm's moment, so a replay asks the same.

`moves()` pairs them by service. `line()` is the evidence's summary, what moved first; `biggest()` ranks the moves of
all measures. A move counts only beyond the measure's floor (its smallest change that means something) and by half
or more: code does the arithmetic, the model reads the result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.signals import BAND, labelled
from app.tools import ToolAnswer

MOVED = 1.5  # × up or down from which a change is called one
SHOWN = 8  # series named per measure
RANKED = 8  # moves named in the ranking of all measures
NAMES = (
    *("job", "container", "deployment", "statefulset", "consumergroup", "datname"),
    *("method", "uri", "name", "reason"),
)

_NS = 'namespace="opspilot-apps"'
_HTTP = f'{_NS}, uri!~"/actuator.*"'


def _count(v: float) -> str:
    return f"{v:.3g}" if abs(v) < 1000 else f"{v:,.0f}"


def _seconds(v: float) -> str:
    return f"{v * 1000:.3g} ms" if abs(v) < 1 else f"{v:.3g} s"


def _share(v: float) -> str:
    return f"{v * 100:.3g} %"


def megabytes(v: float) -> str:
    return f"{v / 1e6:.0f} MB"


@dataclass(frozen=True)
class Measure:
    what: str
    query: str  # PromQL, one series per service (or endpoint, group, ...)
    floor: float  # the smallest change that means something
    show: Callable[[float], str] = _count
    zero: bool = False  # a series that didn't exist before counts as 0 (a counter's label seen for the first time)


def _ratio(of: str, by: str) -> str:
    """The average seconds per event of a timer, over 2 minutes."""
    return (
        f"sum by ({by}) (rate({of}_seconds_sum{{{_NS}}}[2m])) / sum by ({by}) (rate({of}_seconds_count{{{_NS}}}[2m]))"
    )


_REQUESTS = f"sum by (job) (rate(http_server_requests_seconds_count{{{_HTTP}}}[2m]))"
_CALLS = f"sum by (job, name) (rate(resilience4j_circuitbreaker_calls_seconds_count{{{_NS}}}[2m]))"
MEASURES: list[Measure] = [
    Measure("requests per second", _REQUESTS, 0.5),
    Measure(
        "share of 5xx answers",
        f'(sum by (job) (rate(http_server_requests_seconds_count{{{_HTTP}, status=~"5.."}}[2m])) or 0 * {_REQUESTS})'
        f" / {_REQUESTS}",
        0.01,
        _share,
    ),
    Measure(
        "p95 latency per endpoint",
        f"histogram_quantile(0.95, sum by (job, method, uri, le) "
        f"(rate(http_server_requests_seconds_bucket{{{_HTTP}}}[2m])))",
        0.003,
        _seconds,
    ),
    Measure(
        "container restarts in 5 min",
        f"sum by (container) (increase(kube_pod_container_status_restarts_total{{{_NS}}}[5m]))",
        0.5,
    ),
    Measure(  # StatefulSets too: Redis has no traces and no metrics of its own
        "pods ready",
        f"sum by (deployment) (kube_deployment_status_replicas_available{{{_NS}}})"
        f" or sum by (statefulset) (kube_statefulset_status_replicas_ready{{{_NS}}})",
        0.5,
    ),
    Measure(
        "pods wanted",
        f"sum by (deployment) (kube_deployment_spec_replicas{{{_NS}}})"
        f" or sum by (statefulset) (kube_statefulset_replicas{{{_NS}}})",
        0.5,
    ),
    Measure(
        "CPU cores",
        f'sum by (container) (rate(container_cpu_usage_seconds_total{{{_NS}, container!=""}}[2m]))',
        0.1,
    ),
    Measure(
        "memory in use",
        f'sum by (container) (container_memory_working_set_bytes{{{_NS}, container!=""}})',
        30e6,
        megabytes,
    ),
    Measure("share of time in GC pauses", f"sum by (job) (rate(jvm_gc_pause_seconds_sum{{{_NS}}}[2m]))", 0.01, _share),
    Measure("database connections in use", f"sum by (job) (hikaricp_connections_active{{{_NS}}})", 2),
    Measure(
        "database connections allowed (the pool's size, per pod)",
        f"max by (job) (hikaricp_connections_max{{{_NS}}})",
        0.5,
    ),
    Measure("wait for a database connection", _ratio("hikaricp_connections_acquire", "job"), 0.002, _seconds),
    Measure("time a database connection is held", _ratio("hikaricp_connections_usage", "job"), 0.002, _seconds),
    Measure(
        "rows read per second, per database",
        'sum by (datname) (rate(cnpg_pg_stat_database_tup_returned{datname!~"template.*|postgres"}[2m]))',
        2000,
    ),
    # The exporter says -1 for a partition with no committed offset yet ("unknown"): left out, not summed
    Measure("Kafka consumer lag (messages)", "sum by (consumergroup) (kafka_consumergroup_lag >= 0)", 10),
    Measure("time to handle one Kafka message", _ratio("spring_kafka_listener", "job"), 0.02, _seconds),
    Measure(  # the client's own gauge, in ms, over its last 30 s: the round trip from this service to the broker
        "time for one send request to Kafka and its answer",
        f"max by (job) (kafka_producer_request_latency_avg{{{_NS}}}) / 1000",
        0.05,
        _seconds,
    ),
    Measure("outbox backlog (events not yet sent)", f"sum by (job) (outbox_backlog_events{{{_NS}}})", 5),
    Measure(
        "failed Redis calls per second",
        f'sum by (job) (rate({{__name__=~"gateway_ratelimit_redis_errors_total|cache_errors_total", {_NS}}}[2m]))',
        0.05,
        zero=True,
    ),
    Measure(
        "share of failed calls, per circuit breaker (what the service calls)",
        f"(sum by (job, name) (rate(resilience4j_circuitbreaker_calls_seconds_count"
        f'{{{_NS}, kind="failed"}}[2m])) or 0 * {_CALLS}) / {_CALLS}',
        0.05,
        _share,
        zero=True,
    ),
    Measure(
        "open circuit breakers",
        f'sum by (job, name) (resilience4j_circuitbreaker_state{{{_NS}, state!="closed"}})',
        0.5,
    ),
    Measure(
        "orders cancelled per minute, by reason",
        f'sum by (reason) (rate(saga_orders_total{{{_NS}, outcome="cancelled"}}[2m])) * 60',
        0.5,
        zero=True,
    ),
    Measure(
        "p95 time to decide an order",
        f"histogram_quantile(0.95, sum by (job, le) (rate(saga_duration_seconds_bucket{{{_NS}}}[2m])))",
        1,
        _seconds,
    ),
]

# The heap each pod can't free: the lowest of 2 minutes, just after a garbage collection. A leak climbs here
HEAP = f'max by (job) (min_over_time((sum by (job, pod) (jvm_memory_used_bytes{{{_NS}, area="heap"}}))[2m:15s]))'
HEAP_MIN = 20  # minutes shown
HEAP_RISE = 20e6  # bytes: a smaller climb is not called one


@dataclass(frozen=True)
class Move:
    """One series now and before; None: no number (no data, or 0/0 without traffic)."""

    name: str
    now: float | None
    before: float | None
    measure: Measure

    @property
    def factor(self) -> float | None:
        """How many times more (> 1) or less (< 1), softened by the floor so that 0 → a hair is no huge change."""
        before = 0.0 if self.before is None and self.measure.zero else self.before
        if self.now is None or before is None:
            return None
        return (self.now + self.measure.floor) / (before + self.measure.floor)

    @property
    def moved(self) -> bool:
        if self.factor is None or self.now is None:
            return False
        far = abs(self.now - (self.before or 0.0)) >= self.measure.floor
        return far and (self.factor >= MOVED or self.factor <= 1 / MOVED)

    @property
    def size(self) -> float:
        """For ranking: 3 times less counts as much as 3 times more."""
        return max(self.factor, 1 / self.factor) if self.factor else 1.0

    def text(self) -> str:
        show = self.measure.show
        now = "no data" if self.now is None else show(self.now)
        before = "no data" if self.before is None else show(self.before)
        if not self.moved:
            return f"{self.name} {now} (before {before})"
        assert self.now is not None
        way = "UP" if self.now > (self.before or 0.0) else "DOWN"
        return f"{self.name} {way} to {now} (before {before})"


def asked(measure: Measure, at: datetime, before_end: datetime) -> str:
    """One query, both moments: the series now, and their median over the band that ends at `before_end`."""
    back = max(0, int((at - before_end).total_seconds()))
    band = f"[{int(BAND.total_seconds() // 60)}m:30s] offset {back}s"
    return labelled(
        {"now": f"({measure.query})", "before": f"quantile_over_time(0.5, ({measure.query}){band})"}, "when"
    )


def moves(measure: Measure, answer: ToolAnswer) -> list[Move]:
    """The answer's series paired by name; what moved first, the biggest move first."""
    values: dict[str, dict[str, float | None]] = {}
    for series in answer.data.get("series", []):
        labels = series.get("labels", {})
        name = " ".join(labels[k] for k in NAMES if labels.get(k)) or "all"
        values.setdefault(name, {})[labels.get("when", "now")] = _number(series.get("last"))
    found = [Move(name, v.get("now"), v.get("before"), measure) for name, v in values.items()]
    found = [m for m in found if m.now is not None or m.before is not None]
    return sorted(found, key=lambda m: (not m.moved, -m.size, m.name))


def line(measure: Measure, answer: ToolAnswer) -> str:
    found = moves(measure, answer)
    if not found:
        return f"{measure.what}: no data"
    rest = f"; {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return f"{measure.what}: " + "; ".join(m.text() for m in found[:SHOWN]) + rest


def biggest(found: list[Move]) -> str:
    """The ranking of every measure's moves: where to look first."""
    moved = sorted((m for m in found if m.moved), key=lambda m: (-m.size, m.measure.what, m.name))
    if not moved:
        return "what changed most against before the trouble: nothing by half or more"
    shown = "; ".join(f"{m.measure.what}: {m.text()}" for m in moved[:RANKED])
    more = f" ({len(moved) - RANKED} smaller changes in the metrics below)" if len(moved) > RANKED else ""
    return f"what changed most against before the trouble: {shown}{more}"


def heap_line(answer: ToolAnswer) -> str:
    """Each service's heap floor over the last minutes, and whether it only climbs."""
    parts = []
    for series in answer.data.get("series", []):
        samples = [v for v in (_number(s[1]) for s in series.get("samples", [])) if v is not None]
        if not samples:
            continue
        start = len(samples) - 1  # where the climb that lasts until now began
        while start > 0 and samples[start - 1] <= samples[start]:
            start -= 1
        rise = samples[-1] - samples[start]
        note = ""
        if len(samples) - start >= 3 and rise >= HEAP_RISE and samples[-1] >= MOVED * samples[start]:
            note = f" (CLIMBING without a drop since {megabytes(samples[start])})"
        job = series.get("labels", {}).get("job", "all")
        parts.append(f"{job} {' → '.join(f'{v / 1e6:.0f}' for v in samples)} MB{note}")
    what = f"heap that garbage collection can't free, over the last {HEAP_MIN} min"
    return f"{what}: " + ("; ".join(parts) if parts else "no data")


def _number(raw: object) -> float | None:
    if not isinstance(raw, int | float) or raw != raw:  # NaN (0/0: no traffic) is no number
        return None
    return float(raw)
