"""Step 9.9 (ADR 0035): the alarm's own signals against their normal before the alarm (app/signals.py)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import T0, make_alert

from app.signals import (
    FEATURES_FILE,
    MAX_SIGNALS,
    START_UP,
    Reading,
    band_end,
    columns_of,
    feature_queries,
    kind,
    no_reading_line,
    ongoing,
    queries,
    read,
)
from app.tools import ToolAnswer
from mcp_servers.prometheus import PromQL

DETECTOR_FILE = Path(__file__).parents[2] / "ml" / "anomaly-detector" / "features.yaml"


def reading(column: str = "inventory-service.heap_bytes", **stats: float) -> Reading:
    base = {"low": 80e6, "high": 115e6, "now": 100e6, "max": 110e6, "min": 85e6, "slope": 0.0}
    return Reading(column=column, **{**base, **stats})


# ── The detector's signals ──────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.skipif(not DETECTOR_FILE.exists(), reason="not in a checkout of the whole repository")
def test_the_copy_is_the_detectors_file() -> None:
    # The agent's image is built from agent/ only, so it carries a copy; a changed feature must change both
    assert FEATURES_FILE.read_bytes() == DETECTOR_FILE.read_bytes(), "copy ml/anomaly-detector/features.yaml again"


def test_a_column_becomes_the_detectors_query() -> None:
    known = feature_queries()
    assert known["inventory-service.heap_bytes"] == (
        'sum(jvm_memory_used_bytes{namespace="opspilot-apps", job="inventory-service", area="heap"})'
    )
    # zero_when_empty: no request in the last minute means no latency, which the detector reads as 0
    assert known["order-service.order_list_p95_s"].startswith("((histogram_quantile(0.95,")
    assert known["order-service.order_list_p95_s"].endswith(") >= 0 or vector(0))")
    assert "payment-service.error_share_5xx" not in known  # payment-service has no HTTP features


def test_every_query_fits_the_tools_limit() -> None:
    # The prometheus tool takes at most 2000 characters (mcp_servers/prometheus.py): the longest feature, an hour back
    limit = next(m.max_length for m in PromQL.__metadata__[0].metadata if hasattr(m, "max_length"))
    for column in feature_queries():
        for q in queries(column, T0, T0 - timedelta(hours=1)):
            assert len(q) <= limit, (column, len(q))


def test_both_queries_ask_at_the_alarm_with_the_band_moved_back() -> None:
    first, second = queries("inventory-service.heap_bytes", T0, T0 - timedelta(minutes=12))
    assert "[10m:15s] offset 720s" in first and first.count('"stat"') == 3  # low, high, now
    assert "[720s:15s]" in second and "deriv(" in second and second.count('"stat"') == 3  # max, min, slope


def test_each_kind_of_number_is_read_by_its_name() -> None:
    assert kind("error_share_5xx") == "share"  # a share that doesn't end in "_share"
    assert kind("redis_errors_per_s") == "per_s"  # ends in "_s", but is a rate, not seconds
    assert kind("latency_p95_s") == kind("db_wait_s") == "seconds"
    assert kind("heap_bytes") == "bytes"
    assert kind("orders_cancelled_per_min") == "per_min"
    assert kind("cpu_cores") == "cores"
    assert kind("restarts") == kind("consumer_lag") == "count"
    rates = [c for c in feature_queries() if "_per_s" in c]
    assert rates and all(kind(c.split(".", 1)[1]) == "per_s" for c in rates)


# ── What a reading means ────────────────────────────────────────────────────────────────────────────────────────────
def test_a_leak_is_still_out_and_rising() -> None:
    # C02's shape: the heap 80-115 MB before, ~30 MB a minute up since, highest now
    leak = reading(now=170e6, max=172e6, min=90e6, slope=0.5e6)
    assert leak.state == "out" and leak.moving_away
    assert leak.line() == (
        "alarm signal inventory-service.heap_bytes: normal 80 MB to 115 MB in the 10 min before the first alarm; "
        "farthest since then 172 MB; at the alarm's end 170 MB: still out of normal, not recovering; rising 30 MB/min"
    )


def test_a_slow_query_is_still_out_and_flat() -> None:
    # C03's shape: the order list 1.5-2.5 ms before, ~25 ms since, steady
    slow = reading("order-service.order_list_p95_s", low=0.0015, high=0.0025, now=0.025, max=0.031, min=0.0018)
    assert slow.state == "out" and not slow.moving_away
    assert slow.line().endswith("at the alarm's end 25 ms: still out of normal, not recovering")


def test_a_blip_that_healed_is_normal_or_recovering() -> None:
    healed = reading("payment-service.restarts", low=0, high=0, now=0, max=1, min=0)
    assert healed.state == "normal" and healed.line().endswith("back to normal")
    # errors at 20 % at their peak, 3 % now: more than halfway back
    easing = reading("api-gateway.error_share_5xx", low=0, high=0.002, now=0.03, max=0.2, min=0)
    assert easing.state == "recovering"
    assert "recovering (more than halfway back)" in easing.line()


def test_a_flat_band_needs_a_real_change() -> None:
    # 0 % errors before: 0.4 % is within the floor (1 point), 5 % is not
    assert reading("api-gateway.error_share_5xx", low=0, high=0, now=0.004, max=0.004, min=0).state == "normal"
    assert reading("api-gateway.error_share_5xx", low=0, high=0, now=0.05, max=0.05, min=0).state == "out"


def test_a_signal_that_dropped_is_out_too() -> None:
    # the cache's hits went from ~95 % to 0 (its Redis is gone): below the band
    gone = reading("inventory-service.cache_hit_share", low=0.9, high=0.98, now=0.0, max=0.95, min=0.0, slope=-0.001)
    assert gone.state == "out" and gone.moving_away
    assert "falling" in gone.line()


def test_start_up_signals_alone_leave_transient_on_the_table() -> None:
    restarting = [
        reading("order-service.cpu_cores", low=0.1, high=0.2, now=1.5, max=1.6, min=0.1),
        reading("order-service.restarts", low=0, high=0, now=1, max=1, min=0),
    ]
    assert all(r.state == "out" for r in restarting)
    assert {r.feature for r in restarting} <= START_UP
    assert ongoing(restarting) == []
    still = [*restarting, reading("order-service.latency_p95_s", low=0.01, high=0.02, now=0.4, max=0.4, min=0.01)]
    assert ongoing(still) == ["order-service.latency_p95_s"]


# ── Which signals, and asking for them ──────────────────────────────────────────────────────────────────────────────
def test_the_newest_alerts_signals_come_first_each_once() -> None:
    old = make_alert("e1", "order-service", ("cpu_cores", "latency_p95_s"))
    new = make_alert("e2", "inventory-service", ("heap_bytes", "restarts", "not_a_feature"), at=timedelta(minutes=3))
    again = make_alert("e3", "order-service", ("latency_p95_s",), at=timedelta(minutes=1))
    columns = columns_of([old, new, again])
    assert (
        columns
        == [
            "inventory-service.heap_bytes",
            "inventory-service.restarts",
            "order-service.latency_p95_s",
            "order-service.cpu_cores",
        ][:MAX_SIGNALS]
    )
    assert band_end([old, new, again]) == T0 - timedelta(minutes=10)  # the first alarm window's start


class Answers:
    def __init__(self, *data: dict[str, Any] | None) -> None:
        self._data = list(data)
        self.asked: list[Mapping[str, Any]] = []

    def call(self, server: str, tool: str, args: Mapping[str, Any]) -> ToolAnswer:
        self.asked.append(args)
        data = self._data[len(self.asked) - 1]
        if data is None:
            return ToolAnswer(server, tool, dict(args), ok=False, text="Prometheus answered 503")
        return ToolAnswer(server, tool, dict(args), ok=True, text=json.dumps(data), data=data)


def stats(**values: object) -> dict[str, Any]:
    return {"series": [{"labels": {"stat": name}, "last": v} for name, v in values.items()]}


def test_reading_asks_twice_at_the_alarm() -> None:
    tools = Answers(stats(low=80e6, high=115e6, now=170e6), stats(max=172e6, min=90e6, slope=0.5e6))
    answers, found = read(tools, "inventory-service.heap_bytes", T0, T0 - timedelta(minutes=12))
    assert len(answers) == 2 and [a["at"] for a in tools.asked] == ["2026-12-14T09:00:00Z"] * 2
    assert found == reading(now=170e6, max=172e6, min=90e6, slope=0.5e6)


def test_no_band_or_no_answer_is_no_reading() -> None:
    nan = Answers(stats(low="NaN", high=115e6, now=170e6), stats(max=172e6, min=90e6, slope=0.5e6))
    answers, found = read(nan, "inventory-service.heap_bytes", T0, T0)
    assert found is None
    assert no_reading_line("inventory-service.heap_bytes", answers).endswith("to compare (no normal band)")
    failed = Answers(None, stats(max=1, min=0, slope=0))
    answers, found = read(failed, "inventory-service.heap_bytes", T0, T0)
    assert found is None and no_reading_line("x", answers) == "no answer: Prometheus answered 503"
