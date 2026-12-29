"""Every scenario file is valid and inside the fence; the model refuses the mistakes it is there to catch."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from opspilot_chaos import safety, scenario
from opspilot_chaos.prom import parse

ROOT = Path(__file__).resolve().parents[2]

GOOD = """
id: C99
name: Test
description: a test scenario
public: false
duration: 10
inject:
  - set_env: {deployment: order-service, env: {X: "1"}}
signal: {query: up, above: 0}
ground_truth: {root_service: order-service, category: code_bug, remediation: [ROLLBACK_DEPLOYMENT]}
"""


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def test_every_scenario_file_loads_and_is_inside_the_fence() -> None:
    scenarios = scenario.load_all()
    assert {"C11", "C12"} <= set(scenarios)
    for s in scenarios.values():
        safety.check(s)


def test_c07_outruns_every_reader_the_autoscaler_can_add() -> None:
    """ADR 0044: at 500 ms the fault often healed by itself once the autoscaler had added pods, so C07 proved nothing.
    Three readers (one per partition of orders.events) must fall behind too, by a clear margin. And one batch must end
    well inside Kafka's 5 minutes, or the reader is thrown out of its group and the fault becomes another one."""
    c07 = scenario.load_all()["C07"]
    env = next(i.set_env.env for i in c07.inject if i.set_env)
    seconds = int(env["CHAOS_CONSUMER_DELAY_MS"]) / 1000
    arriving = 1.47 * 2  # messages a second: orders from its 20 shoppers, as measured on 2026-12-29, two for each
    assert c07.load is not None and c07.load.users == 20
    assert arriving > 1.3 * (3 / seconds)

    lab = yaml.safe_load((ROOT / "deploy/helm/opspilot/values-chaos.yaml").read_text())
    batch = int(lab["inventory-service"]["env"]["SPRING_KAFKA_CONSUMER_MAXPOLLRECORDS"])
    assert batch * seconds < 300 / 2


def test_a_good_file_loads(tmp_path: Path) -> None:
    s = scenario.load(write(tmp_path, "C99.yaml", GOOD))
    assert s.id == "C99" and s.load.users == 5 and s.revert == "auto" and s.signal.within == 180


def test_the_file_name_must_be_the_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must be named C99.yaml"):
        scenario.load(write(tmp_path, "C98.yaml", GOOD))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("duration: 10", "duraton: 10"), "duraton"),  # a typo is an error, not silently ignored
        (("category: code_bug", "category: gremlins"), "category"),
        (("[ROLLBACK_DEPLOYMENT]", "[REBOOT_EVERYTHING]"), "remediation"),
        (("id: C99", "id: X1"), "id"),
        # two valid actions in one list item: only the "exactly one" rule can catch it
        (("  - set_env:", "  - scale: {kind: StatefulSet, name: redis, replicas: 0}\n    set_env:"), "exactly one"),
    ],
)
def test_mistakes_are_refused(tmp_path: Path, change: tuple[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        scenario.load(write(tmp_path, "C99.yaml", GOOD.replace(*change)))


def chaos(spec: dict[str, object]) -> scenario.Scenario:
    data = scenario.Scenario.model_validate(
        {
            "id": "C99",
            "name": "t",
            "description": "t",
            "public": False,
            "duration": 1,
            "inject": [{"chaos_mesh": {"kind": "NetworkChaos", "spec": spec}}],
            "signal": {"query": "up", "above": 0},
            "ground_truth": {"root_service": "x", "category": "network_latency", "remediation": ["NO_ACTION"]},
        }
    )
    return data


@pytest.mark.parametrize(
    "spec",
    [
        {"selector": {"namespaces": ["opspilot-data"]}},
        {"selector": {"namespaces": ["opspilot-apps", "kube-system"]}},
        {"selector": {"labelSelectors": {"app": "x"}}},  # no namespaces: would default to chaos-mesh's own
        {"action": "delay"},  # no selector at all
        {"selector": {"namespaces": ["opspilot-apps"]}, "target": {"selector": {"namespaces": ["opspilot-data"]}}},
    ],
)
def test_the_fence_refuses(spec: dict[str, object]) -> None:
    with pytest.raises(safety.NotAllowed):
        safety.check(chaos(spec))


def test_the_fence_allows_the_shop() -> None:
    safety.check(chaos({"selector": {"namespaces": ["opspilot-apps"]}, "externalTargets": ["kafka.example"]}))


@pytest.mark.parametrize(
    ("kind", "spec", "described"),
    [
        ("PodChaos", {"action": "pod-kill"}, "create a PodChaos (pod-kill)"),
        ("NetworkChaos", {"action": "delay"}, "create a NetworkChaos (delay)"),
        ("StressChaos", {"stressors": {"cpu": {"workers": 1}}}, "create a StressChaos (cpu)"),  # no action field
    ],
)
def test_a_chaos_mesh_step_says_what_it_does(kind: str, spec: dict[str, object], described: str) -> None:
    action = scenario.Action.model_validate({"chaos_mesh": {"kind": kind, "spec": spec}})
    assert action.describe() == described


def test_prometheus_answers_are_read() -> None:
    vector = {"data": {"resultType": "vector", "result": [{"value": [0, "2"]}, {"value": [0, "1.5"]}]}}
    assert parse(vector) == 3.5
    assert parse({"data": {"resultType": "vector", "result": []}}) is None
    assert parse({"data": {"resultType": "vector", "result": [{"value": [0, "NaN"]}]}}) is None
    assert parse({"data": {"resultType": "scalar", "result": [0, "4"]}}) == 4.0


@pytest.mark.parametrize(
    "load",
    [{"order_lists": -1}, {"order_list_status": "SHIPPED"}, {"order_list_status": "pending"}, {"users": 61}],
)
def test_a_wrong_load_is_refused(load: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        scenario.Load.model_validate(load)


def test_the_load_says_what_it_sends() -> None:
    assert scenario.Load(users=10).describe() == "10 shoppers"
    heavy = scenario.Load(users=40, order_lists=30, order_list_status="CONFIRMED")
    assert heavy.describe() == "40 shoppers, order list (CONFIRMED) weight 30"
