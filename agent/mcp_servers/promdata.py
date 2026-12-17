"""Prometheus' result shapes (vector, matrix, scalar, string) turned into short Series. Prometheus answers in them,
and so does Loki for metric queries such as count_over_time, so both servers use this."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import HIDDEN, Number, ToolError, clip, is_lab, iso, number

T = TypeVar("T")
SAMPLES = 12  # values kept per series over a window: enough to see the shape (a step, a ramp), small enough for 4 KB


class Series(BaseModel):
    """One time series. From an instant query only `labels` and `last`; from a window also how many points, the
    extremes and up to 12 (time, value) samples spread evenly over it, the first and the last included."""

    model_config = ConfigDict(frozen=True)

    labels: dict[str, str]
    last: Number
    points: int = 1
    min: Number | None = None
    max: Number | None = None
    samples: list[tuple[str, Number]] = Field(default_factory=list)


def series_of(data: dict[str, Any]) -> list[Series]:
    """The "data" part of a query answer → series, biggest last value first (the worst error rate, the slowest
    latency: what an investigation looks at first, and what is kept when an answer must be cut to 4 KB)."""
    kind, result = data.get("resultType"), data.get("result")
    if kind == "vector":
        found = [Series(labels=_labels(r["metric"]), last=number(r["value"][1])) for r in result or []]
    elif kind == "matrix":
        found = [_window(r["metric"], r["values"]) for r in result or [] if r.get("values")]
    elif kind == "scalar" and result:
        found = [Series(labels={}, last=number(result[1]))]
    elif kind == "string" and result:
        found = [Series(labels={}, last=clip(str(result[1]), 200))]
    elif kind in ("vector", "matrix", "scalar", "string"):
        found = []
    else:
        raise ToolError(f"unexpected result type {kind!r}")
    return sorted(found, key=_biggest_first)


def _labels(metric: dict[str, str]) -> dict[str, str]:
    """A lab name in a label (Spring's exception="InjectedFaultException" on the request counters) becomes "[hidden]"
    (common.LAB); the series and its numbers stay."""
    return {key: HIDDEN if is_lab(value) else clip(value, 120) for key, value in metric.items()}


def _window(metric: dict[str, str], values: list[list[Any]]) -> Series:
    points = [(iso(datetime.fromtimestamp(float(at), UTC)), number(raw)) for at, raw in values]
    finite = [value for _, value in points if isinstance(value, float)]
    return Series(
        labels=_labels(metric),
        last=points[-1][1],
        points=len(points),
        min=min(finite) if finite else None,
        max=max(finite) if finite else None,
        samples=spread(points),
    )


def spread(items: list[T], count: int = SAMPLES) -> list[T]:
    """At most `count` items, evenly spaced, the first and the last always among them."""
    if len(items) <= count:
        return items
    picked = sorted({round(i * (len(items) - 1) / (count - 1)) for i in range(count)})
    return [items[i] for i in picked]


def _biggest_first(series: Series) -> tuple[int, float]:
    return (0, -series.last) if isinstance(series.last, float) else (1, 0.0)  # NaN / +Inf / text after the numbers
