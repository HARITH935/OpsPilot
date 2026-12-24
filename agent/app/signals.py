"""The alarm's own signals over time (step 9.9, ADR 0035): before the alarm, at its peak, and at its end.

The detector alarms on a 10-minute window and names its top signals ("inventory-service.heap_bytes"). Until 9.9 the
investigation asked every metric once, at the alarm's moment, and Kubernetes once, "now". A fault that was still
going on then looked healed: pods ready again, nothing to compare the numbers with. In the three graded runs
"transient" was the most common wrong answer (5 of the 9 misses of the third), and in 10.4c it cost C02 and C03 their
fix pull requests. The prompt already said "alarms that continue contradict transient"; the model didn't follow it.

So code now measures it. For each alarmed signal, two Prometheus queries at the alarm's moment (event time: a replay
asks the same; two because the tool takes at most 2000 characters of PromQL) give its normal band, from 10 minutes
that end 5 minutes before the incident's first alarm (9.10, ADR 0039), and its average over the last minute; then its
farthest values since and its slope over the last 5 minutes. A `Reading` says what that means: back to normal,
recovering (more than halfway back), or still out of normal, and whether it is still moving away (rising or falling).

Two uses (app/investigation.py, app/reasoning.py):
- each reading is a piece of evidence, so the model sees the shape and not only one number;
- `ongoing()`: alarmed signals still out of normal and not recovering. While there is one, the model is not offered
  the category "transient" at all (its answer's schema leaves it out). Signals that move at every pod start or with
  the traffic (`START_UP`) don't count: on their own they say a pod (re)started, which "transient" may well be.

The signals' PromQL is the detector's own: `features.yaml` here is a copy of ml/anomaly-detector/features.yaml
(test_signals.py keeps the two equal), rendered as the detector renders it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Literal

import yaml

from app.state import Alert
from app.tools import ToolAnswer, Tools
from mcp_servers.common import iso

FEATURES_FILE = Path(__file__).with_name("features.yaml")
PLACEHOLDER = "{service}"
BAND = timedelta(minutes=10)  # the normal band: 10 minutes ...
LEAD = timedelta(
    minutes=5
)  # ... that end 5 minutes before the first alarm (9.10): a fault alarms 1-3 min after it starts
STEP = "15s"  # the detector's step (features.yaml step_seconds)
SLOPE_MIN = 5  # the slope is fitted over the last 5 minutes (PromQL deriv: least squares)
MAX_SIGNALS = 4  # signals read per look: two queries each
# Move at every pod start or with the traffic. Out of normal on their own, they say a pod (re)started or the load
# changed: what "transient" (a pod killed and replaced) looks like. They don't keep "transient" off the table.
START_UP = frozenset({"restarts", "pods_ready", "cpu_cores", "gc_share", "requests_per_s", "provider_calls_per_s"})

State = Literal["normal", "recovering", "out"]
_STATS = ("low", "high", "now", "max", "min", "slope")


@dataclass(frozen=True)
class Reading:
    """One alarmed signal: its normal band (the 10th to the 90th percentile before), its last minute's average, its
    extremes since the band and its slope per second."""

    column: str  # "<service>.<feature>"
    low: float
    high: float
    now: float
    max: float
    min: float
    slope: float

    @property
    def feature(self) -> str:
        return self.column.split(".", 1)[-1]

    @property
    def tolerance(self) -> float:
        """How far outside the band still counts as normal: half the band's width, a fifth of its middle, or the
        feature's smallest meaningful change, whichever is largest (a flat band, like 0 restarts, has no width)."""
        middle = (self.high + self.low) / 2
        return max(0.5 * (self.high - self.low), 0.2 * abs(middle), _floor(self.feature))

    def away(self, value: float) -> float:
        """How far `value` lies outside the band and its tolerance; 0 inside."""
        return max(0.0, value - (self.high + self.tolerance), (self.low - self.tolerance) - value)

    @property
    def state(self) -> State:
        now, peak = self.away(self.now), max(self.away(self.max), self.away(self.min))
        if now == 0:
            return "normal"
        return "recovering" if now <= 0.5 * peak else "out"

    @property
    def moving_away(self) -> bool:
        """Still moving away from the band: over the slope's 5 minutes it would go farther than the tolerance."""
        drift = self.slope * SLOPE_MIN * 60
        above = self.now > self.high
        return (drift if above else -drift) > self.tolerance

    def line(self) -> str:
        """The evidence's summary, in the feature's units."""
        u = _unit(self.feature)
        if self.state == "normal":
            verdict = "back to normal"
        elif self.state == "recovering":
            verdict = "out of normal but recovering (more than halfway back)"
        else:
            verdict = "still out of normal, not recovering"
            if self.moving_away:
                way = "rising" if self.slope > 0 else "falling"
                verdict += f"; {way} {u(abs(self.slope) * 60)}/min"
        far = self.max if self.away(self.max) >= self.away(self.min) else self.min
        return (
            f"alarm signal {self.column}: normal {u(self.low)} to {u(self.high)} in {_minutes(BAND)} min before "
            f"the trouble; farthest since then {u(far)}; at the alarm's end {u(self.now)}: {verdict}"
        )


def ongoing(readings: list[Reading]) -> list[str]:
    """The alarmed signals still out of normal and not recovering, START_UP ones left out: while there is one, the
    trouble is going on and "transient" is not offered."""
    return [r.column for r in readings if r.state == "out" and r.feature not in START_UP]


def columns_of(alerts: list[Alert]) -> list[str]:
    """The alarmed signals the detector's file knows, the newest alert's first, each once, at most MAX_SIGNALS."""
    known = feature_queries()
    seen: list[str] = []
    for alert in sorted(alerts, key=lambda a: a.payload.window_end, reverse=True):
        for signal in alert.payload.top_signals:
            if signal.column in known and signal.column not in seen:
                seen.append(signal.column)
    return seen[:MAX_SIGNALS]


def band_end(alerts: list[Alert]) -> datetime:
    """Where "before the trouble" ends: LEAD before the incident's first alarm. Until 9.10 it was the start of that
    alarm's 10-minute window, so the band lay 20 to 10 minutes back, where a start-up or the previous trouble often
    was: C08's CPU got "normal 0.06 to 1.84 cores" and its 1.0 looked normal (ADR 0039)."""
    return min(a.payload.window_end for a in alerts) - LEAD


def queries(column: str, at: datetime, since: datetime) -> tuple[str, str]:
    """Two PromQL queries, both asked at `at`, whose series are a Reading's numbers, each labelled stat=<name>:
    the band (moved back to before `since` with `offset`) and the last minute; then the extremes from `since` to `at`
    and the slope."""
    e = feature_queries()[column]
    back = max(0, int((at - since).total_seconds()))
    span = max(60, back)  # a subquery needs a range: at least a minute
    band = f"[{_minutes(BAND)}m:{STEP}] offset {back}s"
    first = {
        "low": f"quantile_over_time(0.1, ({e}){band})",
        "high": f"quantile_over_time(0.9, ({e}){band})",
        "now": f"avg_over_time(({e})[1m:{STEP}])",
    }
    second = {
        "max": f"max_over_time(({e})[{span}s:{STEP}])",
        "min": f"min_over_time(({e})[{span}s:{STEP}])",
        "slope": f"deriv(({e})[{SLOPE_MIN}m:{STEP}])",
    }
    return labelled(first, "stat"), labelled(second, "stat")


def read(tools: Tools, column: str, at: datetime, since: datetime) -> tuple[list[ToolAnswer], Reading | None]:
    """Ask Prometheus; the Reading, or None when a number is missing (no data before the alarm: nothing to compare)."""
    asked = queries(column, at, since)
    answers = [tools.call("prometheus", "query_promql", {"query": q, "at": iso(at)}) for q in asked]
    stats: dict[str, float] = {}
    for answer in answers:
        for series in answer.data.get("series", []):
            name, value = series.get("labels", {}).get("stat"), series.get("last")
            if name in _STATS and isinstance(value, int | float) and value == value:  # NaN is no number
                stats[name] = float(value)
    if not all(a.ok for a in answers) or set(stats) != set(_STATS):
        return answers, None
    return answers, Reading(column=column, **stats)


def no_reading_line(column: str, answers: list[ToolAnswer]) -> str:
    failed = [a for a in answers if not a.ok]
    if failed:
        return f"no answer: {failed[0].text[:200]}"
    return f"alarm signal {column}: not enough data before or during the alarm to compare (no normal band)"


def labelled(parts: dict[str, str], label: str) -> str:
    """One query whose series are `parts`, each with `label`=<its name>: label_replace copies `.*` of a label the
    aggregated series doesn't have (__name__, empty), so it always matches and sets the label."""
    return " or ".join(f'label_replace({p}, "{label}", "{name}", "__name__", ".*")' for name, p in parts.items())


@cache
def feature_queries(path: Path = FEATURES_FILE) -> dict[str, str]:
    """Every column → its PromQL, as the detector renders it (opspilot_detector/features.py): the template with the
    service's name, or the service's own query; one line; an empty answer read as 0 where the file says so."""
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    zero = set(spec.get("zero_when_empty", []))
    found: dict[str, str] = {}
    for service, wanted in spec["services"].items():
        named = {n: spec["templates"][n].replace(PLACEHOLDER, service) for n in wanted.get("templates", [])}
        named |= dict(wanted.get("own", {}))
        for name, raw in named.items():
            e = " ".join(raw.split())
            found[f"{service}.{name}"] = f"(({e}) >= 0 or vector(0))" if name in zero else e
    return found


def _minutes(span: timedelta) -> int:
    return int(span.total_seconds() // 60)


Kind = Literal["per_s", "per_min", "share", "bytes", "seconds", "cores", "count"]


def kind(feature: str) -> Kind:
    """What a feature's numbers are, from its name. The order matters: "redis_errors_per_s" ends in "_s" too, and
    "error_share_5xx" is a share that doesn't end in "_share"."""
    if feature.endswith("_per_s"):
        return "per_s"
    if feature.endswith("_per_min"):
        return "per_min"
    if "_share" in feature:
        return "share"
    if feature.endswith("_bytes"):
        return "bytes"
    if feature.endswith("_s"):
        return "seconds"
    return "cores" if feature == "cpu_cores" else "count"


# The smallest change of each kind that means something: a flat band (0 restarts, 0 % errors) has no width, and
# without a floor a hair's difference would count as "out of normal"
FLOOR: dict[Kind, float] = {
    "per_s": 0.1,
    "per_min": 0.5,
    "share": 0.01,  # 1 percentage point
    "bytes": 10e6,  # 10 MB
    "seconds": 0.005,  # 5 ms
    "cores": 0.05,
    "count": 0.5,  # restarts, pods, messages, connections: a change of one
}


def _floor(feature: str) -> float:
    return FLOOR[kind(feature)]


def _unit(feature: str) -> Callable[[float], str]:
    """A formatter for the feature's values."""
    match kind(feature):
        case "per_s":
            return lambda v: f"{v:.3g}/s"
        case "per_min":
            return lambda v: f"{v:.3g}/min"
        case "share":
            return lambda v: f"{v * 100:.3g} %"
        case "bytes":
            return lambda v: f"{v / 1e6:.4g} MB"
        case "seconds":
            return lambda v: f"{v * 1000:.3g} ms" if abs(v) < 1 else f"{v:.3g} s"
        case _:
            return lambda v: f"{v:.3g}"
