"""Step 9.10 (ADR 0039): the check that the evidence shows each scenario's deciding fact, on code's own words."""

from __future__ import annotations

import re
from pathlib import Path

from test_comparison import CPU, PODS, pairs

from app.comparison import MEASURES, line
from factcheck import FACTS, missing_facts

APP = Path(__file__).parents[1] / "app"


def test_every_scenario_has_a_fact_and_every_pattern_compiles() -> None:
    assert sorted(FACTS) == [f"C{n:02}" for n in range(1, 13)]
    assert all(re.compile(p) for patterns in FACTS.values() for p in patterns)


def test_a_fact_counts_only_for_the_right_service() -> None:
    assert not missing_facts("C08", [line(CPU, pairs("container", inventory_service=(1.0, 0.1)))])
    assert missing_facts("C08", [line(CPU, pairs("container", order_service=(1.0, 0.1), inventory_service=(0.1, 0.1)))])
    assert not missing_facts("C09", [line(PODS, pairs("statefulset", redis=(0.0, 1.0)))])
    assert missing_facts("C09", [line(PODS, pairs("statefulset", redis=(1.0, 1.0)))])


def test_a_slow_path_to_kafka_is_one_service_s_not_the_broker_s() -> None:
    send = next(m for m in MEASURES if m.what.startswith("time for one send"))
    only = line(send, pairs("job", payment_service=(0.8, 0.005), order_service=(0.005, 0.005)))
    every = line(send, pairs("job", payment_service=(0.8, 0.005), order_service=(0.9, 0.005)))
    assert not missing_facts("C04", [only]) and missing_facts("C04", [every])


def test_the_agent_never_sees_the_facts() -> None:
    assert not any("factcheck" in f.read_text(encoding="utf-8") for f in APP.rglob("*.py"))
