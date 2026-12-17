"""The runner's promises: it reverts whatever happens, restores exactly what was there, and only passes when the
fault showed and the shop recovered."""

from __future__ import annotations

import pytest

from opspilot_chaos.runner import SAMPLE, Runner
from opspilot_chaos.scenario import Scenario
from tests.fakes import FakeAnnotations, FakeClock, FakeCluster, FakePrometheus, FakeTraffic


def scenario(**overrides: object) -> Scenario:
    data: dict[str, object] = {
        "id": "C12",
        "name": "Payment provider failures",
        "description": "half of all payments fail",
        "public": True,
        "duration": 60,
        "inject": [{"set_env": {"deployment": "payment-service", "env": {"PAYMENT_FAILURE_RATE": "0.5"}}}],
        "signal": {"query": "failures", "above": 0, "within": 240},
        "ground_truth": {
            "root_service": "payment-service",
            "category": "external_dependency",
            "remediation": ["NO_ACTION"],
        },
    }
    data.update(overrides)
    return Scenario.model_validate(data)


def make(cluster: FakeCluster, rule, order="CONFIRMED", annotations=None, log=None, warmup_at_least=0, hold_at_least=0):  # noqa: ANN001
    clock, traffic = FakeClock(), FakeTraffic()
    runner = Runner(
        cluster,
        FakePrometheus(rule),
        traffic,
        lambda: order,
        cooldown=0,
        warmup_at_least=warmup_at_least,
        hold_at_least=hold_at_least,
        annotations=annotations,
        log=log or (lambda _: None),
        sleep=clock.sleep,
        now=clock.now,
    )
    return runner, clock, traffic


def failing_while_set(cluster: FakeCluster):  # noqa: ANN201
    """The signal: 3 failures a minute while PAYMENT_FAILURE_RATE is set, no data otherwise."""
    return lambda: 3.0 if "PAYMENT_FAILURE_RATE" in cluster.env["payment-service"] else None


def test_happy_path_injects_sees_the_signal_and_restores_exactly() -> None:
    cluster = FakeCluster()
    before = dict(cluster.env["payment-service"])
    runner, clock, traffic = make(cluster, failing_while_set(cluster))

    result = runner.run(scenario())

    assert result.passed, result.errors
    assert result.signal_value == 3.0 and result.seconds_to_signal == 0
    assert cluster.env["payment-service"] == before  # the new key is gone again, the Secret refs untouched
    assert result.order_after == "CONFIRMED"
    assert traffic.started == [5] and traffic.stopped == 1
    assert clock.t >= 60  # the fault stayed on for its duration


def test_the_scenarios_load_reaches_the_traffic() -> None:
    cluster = FakeCluster()
    runner, _, traffic = make(cluster, failing_while_set(cluster))
    load = {"users": 40, "order_lists": 30, "order_list_status": "CONFIRMED", "warmup": 90}

    runner.run(scenario(load=load))

    assert traffic.loads[0].model_dump() == load  # all of it, not only the number of shoppers


def test_the_warm_up_shops_before_the_quiet_check() -> None:
    cluster, seen = FakeCluster(), []
    holder: dict[str, FakeClock] = {}
    runner, clock, traffic = make(cluster, lambda: seen.append(holder["clock"].t) or failing_while_set(cluster)())
    holder["clock"] = clock

    assert runner.run(scenario(load={"users": 10, "order_lists": 3, "warmup": 90})).passed
    assert traffic.started == [10] and seen[0] >= 90  # the first look at the signal is after 90 s of shopping


def test_a_graded_run_shops_at_least_its_warm_up_before_every_fault() -> None:
    for own, at_least, expected in ((0, 720, 720), (90, 720, 720), (300, 200, 300), (90, 0, 90), (0, 0, 0)):
        cluster, seen = FakeCluster(), []
        holder: dict[str, FakeClock] = {}
        runner, clock, _ = make(
            cluster,
            lambda: seen.append(holder["clock"].t) or failing_while_set(cluster)(),  # noqa: B023 (used at once)
            warmup_at_least=at_least,
        )
        holder["clock"] = clock
        result = runner.run(scenario(load={"warmup": own}))
        assert result.passed and result.warmup_seconds == expected, (own, at_least)
        assert seen[0] == expected  # the first look at the signal comes after exactly that much shopping
        assert result.root_service == "payment-service"  # graded later without the scenario file
        assert result.category == "external_dependency"  # the agent is graded on both (9.6)


def test_a_graded_run_holds_every_fault_at_least_its_minimum() -> None:
    for duration, at_least, expected in ((60, 420, 420), (60, 0, 60), (600, 420, 600)):
        cluster = FakeCluster()
        runner, clock, _ = make(cluster, failing_while_set(cluster), hold_at_least=at_least)
        result = runner.run(scenario(duration=duration))
        assert result.passed and result.held_seconds == expected, (duration, at_least)
        assert len(result.signal_during) == -(-expected // SAMPLE)  # sampled all the way through
        assert clock.t >= expected and "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]


def test_a_signal_the_load_alone_makes_is_caught_after_the_warm_up() -> None:
    """The order list is slow without any fault (no data until the shoppers start, then above the line). Without a
    warm-up the quiet check reads "no data" and the normal slowness later counts as the fault: a false pass."""
    holder: dict[str, FakeClock] = {}

    def slow_once_shopping() -> float | None:
        return None if holder["clock"].t < 30 else 0.06

    cluster = FakeCluster()
    runner, holder["clock"], _ = make(cluster, slow_once_shopping)
    assert runner.run(scenario(signal={"query": "p95", "above": 0.03, "within": 240})).passed  # the false pass

    cluster = FakeCluster()
    runner, holder["clock"], _ = make(cluster, slow_once_shopping)
    result = runner.run(scenario(signal={"query": "p95", "above": 0.03, "within": 240}, load={"warmup": 60}))
    assert not result.passed and result.signal_before == 0.06
    assert any("already above" in e for e in result.errors)
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]  # nothing was broken


def test_the_value_before_the_fault_is_always_logged() -> None:
    cluster, lines, clock = FakeCluster(), [], FakeClock()
    rule = failing_while_set(cluster)
    runner = Runner(
        cluster,
        FakePrometheus(rule),
        FakeTraffic(),
        lambda: "CONFIRMED",
        cooldown=0,
        log=lines.append,
        sleep=clock.sleep,
        now=clock.now,
    )

    assert runner.run(scenario()).passed
    assert "      signal before the fault: no data" in lines  # quiet at once: still shown, to compare with the fault


def test_a_value_that_was_there_before_is_put_back() -> None:
    cluster = FakeCluster()
    runner, _, _ = make(cluster, lambda: 1.0 if cluster.env["order-service"]["EXTRA"] == "changed" else 0.0)

    result = runner.run(scenario(inject=[{"set_env": {"deployment": "order-service", "env": {"EXTRA": "changed"}}}]))

    assert result.passed, result.errors
    assert cluster.env["order-service"]["EXTRA"] == "kept"


def test_signal_never_shows_fails_but_still_reverts() -> None:
    cluster = FakeCluster()
    runner, clock, traffic = make(cluster, lambda: 0.0)

    result = runner.run(scenario())

    assert not result.passed
    assert "never above 0" in result.errors[0]
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]
    assert clock.t < 60 + 240 + 300  # didn't keep the fault on for `duration` after giving up
    assert traffic.stopped == 1


def test_an_error_while_broken_still_reverts() -> None:
    cluster = FakeCluster()

    def boom() -> float:
        if "PAYMENT_FAILURE_RATE" in cluster.env["payment-service"]:
            raise RuntimeError("Prometheus fell over")
        return 0.0

    runner, _, _ = make(cluster, boom)
    result = runner.run(scenario())

    assert not result.passed
    assert "Prometheus fell over" in result.errors[0]
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]


def test_ctrl_c_while_broken_reverts_and_stops_the_traffic() -> None:
    cluster = FakeCluster()
    clock, traffic = FakeClock(), FakeTraffic()

    def sleep(seconds: float) -> None:
        if "PAYMENT_FAILURE_RATE" in cluster.env["payment-service"] and seconds == SAMPLE:
            raise KeyboardInterrupt  # pressed while the fault stays on (it is held in steps of SAMPLE seconds)
        clock.sleep(seconds)

    runner = Runner(
        cluster,
        FakePrometheus(failing_while_set(cluster)),
        traffic,
        lambda: "CONFIRMED",
        cooldown=0,
        log=lambda _: None,
        sleep=sleep,
        now=clock.now,
    )
    with pytest.raises(KeyboardInterrupt):
        runner.run(scenario())
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]
    assert traffic.stopped == 1


def test_signal_already_firing_before_the_fault_injects_nothing() -> None:
    cluster = FakeCluster()
    runner, _, _ = make(cluster, lambda: 7.0)

    result = runner.run(scenario())

    assert not result.passed
    assert "already above" in result.errors[0]
    assert "set_env" not in cluster.calls


def test_a_value_from_a_secret_is_never_overwritten() -> None:
    cluster = FakeCluster()
    runner, _, _ = make(cluster, lambda: 0.0)

    result = runner.run(scenario(inject=[{"set_env": {"deployment": "payment-service", "env": {"DB_PASSWORD": "x"}}}]))

    assert not result.passed
    assert "Secret" in result.errors[0]
    assert cluster.env["payment-service"]["DB_PASSWORD"] is None
    assert "set_env" not in cluster.calls


def test_later_steps_fail_earlier_ones_are_undone() -> None:
    cluster = FakeCluster()
    cluster.fail_on = "create_chaos"
    runner, _, _ = make(cluster, lambda: 0.0)
    pod_kill = {
        "kind": "PodChaos",
        "spec": {"action": "pod-kill", "mode": "one", "selector": {"namespaces": ["opspilot-apps"]}},
    }
    first = {"scale": {"kind": "StatefulSet", "name": "redis", "replicas": 0}}

    result = runner.run(scenario(inject=[first, {"chaos_mesh": pod_kill}]))

    assert not result.passed
    assert cluster.replica_counts[("StatefulSet", "redis")] == 1  # the scale before it was undone


def test_scale_and_chaos_mesh_are_undone() -> None:
    cluster = FakeCluster()
    runner, _, _ = make(cluster, lambda: 1.0 if cluster.replica_counts[("StatefulSet", "redis")] == 0 else 0.0)
    kill = {
        "kind": "PodChaos",
        "spec": {"action": "pod-kill", "mode": "one", "selector": {"namespaces": ["opspilot-apps"]}},
    }

    result = runner.run(
        scenario(inject=[{"scale": {"kind": "StatefulSet", "name": "redis", "replicas": 0}}, {"chaos_mesh": kill}])
    )

    assert result.passed, result.errors
    assert cluster.replica_counts[("StatefulSet", "redis")] == 1
    assert cluster.chaos == {}  # the experiment was deleted
    # undone in reverse order: the experiment (step 2) is deleted before Redis (step 1) is scaled back
    last_scale = max(i for i, call in enumerate(cluster.calls) if call == "scale")
    assert cluster.calls.index("delete_chaos") < last_scale


def test_outside_the_fence_is_refused_before_anything_happens() -> None:
    cluster = FakeCluster()
    runner, _, traffic = make(cluster, lambda: 0.0)
    kill_db = {
        "kind": "PodChaos",
        "spec": {"action": "pod-kill", "mode": "one", "selector": {"namespaces": ["opspilot-data"]}},
    }

    result = runner.run(scenario(inject=[{"chaos_mesh": kill_db}]))

    assert not result.passed and result.errors[0].startswith("refused")
    assert cluster.calls == [] and traffic.started == []


def test_not_recovered_or_no_order_fails() -> None:
    cluster = FakeCluster()
    cluster.unready_rounds = 1000  # never ready again
    runner, _, _ = make(cluster, failing_while_set(cluster))
    assert "not recovered" in runner.run(scenario()).errors[0]

    cluster = FakeCluster()
    runner, _, _ = make(cluster, failing_while_set(cluster), order="CANCELLED")
    result = runner.run(scenario())
    assert not result.passed and "no order CONFIRMED" in result.errors[0]


def test_recovery_waits_for_the_rollout() -> None:
    cluster = FakeCluster()
    cluster.unready_rounds = 3
    runner, _, _ = make(cluster, failing_while_set(cluster))

    result = runner.run(scenario())

    assert result.passed, result.errors
    assert result.seconds_to_recover == 15  # three rounds of 5 s


def test_the_signal_is_noted_while_the_fault_stays_on() -> None:
    cluster = FakeCluster()
    runner, _, _ = make(cluster, failing_while_set(cluster))

    result = runner.run(scenario(duration=75))

    assert result.passed
    assert result.signal_during == [3.0, 3.0, 3.0]  # after 30, 60 and 75 s of the fault


def test_a_slow_signal_is_logged_every_30_seconds() -> None:
    cluster = FakeCluster()
    lines: list[str] = []
    clock, traffic = FakeClock(), FakeTraffic()
    runner = Runner(
        cluster,
        FakePrometheus(lambda: 0.0),  # never rises
        traffic,
        lambda: "CONFIRMED",
        cooldown=0,
        log=lines.append,
        sleep=clock.sleep,
        now=clock.now,
    )

    result = runner.run(scenario(signal={"query": "q", "above": 0, "within": 100}))

    assert not result.passed
    waiting = [line.strip() for line in lines if line.strip().startswith("fault in:")]
    assert waiting == [
        "fault in: signal 0 after 30 s",
        "fault in: signal 0 after 60 s",
        "fault in: signal 0 after 90 s",
    ]


def test_the_pods_of_the_touched_deployments_are_noted_before_the_fault() -> None:
    cluster = FakeCluster()
    cluster.replica_counts[("Deployment", "payment-service")] = 3  # e.g. the HPA already scaled out
    lines: list[str] = []
    clock, traffic = FakeClock(), FakeTraffic()
    runner = Runner(
        cluster,
        FakePrometheus(failing_while_set(cluster)),
        traffic,
        lambda: "CONFIRMED",
        cooldown=0,
        log=lines.append,
        sleep=clock.sleep,
        now=clock.now,
    )

    result = runner.run(scenario())

    assert result.passed, result.errors
    assert result.pods_before == {"payment-service": 3}
    assert "      pods before the fault: payment-service 3" in lines


def test_pods_that_cannot_be_read_are_left_out_without_failing() -> None:
    cluster = FakeCluster()  # knows no Deployment replicas: replicas() raises
    runner, _, _ = make(cluster, failing_while_set(cluster))

    result = runner.run(scenario())

    assert result.passed, result.errors
    assert result.pods_before == {}


def test_a_chaos_mesh_step_counts_the_pods_it_selects() -> None:
    cluster = FakeCluster()
    cluster.replica_counts[("Deployment", "order-service")] = 1
    pod_kill = {
        "chaos_mesh": {
            "kind": "PodChaos",
            "spec": {
                "action": "pod-kill",
                "mode": "one",
                "selector": {
                    "namespaces": ["opspilot-apps"],
                    "labelSelectors": {"app.kubernetes.io/name": "order-service"},
                },
            },
        }
    }
    runner, _, _ = make(cluster, lambda: 1.0 if cluster.chaos else 0.0)

    result = runner.run(scenario(inject=[pod_kill]))

    assert result.passed, result.errors
    assert result.pods_before == {"order-service": 1}


def test_the_fault_is_marked_on_the_dashboards_from_injection_to_revert() -> None:
    cluster = FakeCluster()
    grafana = FakeAnnotations(cluster.calls)
    runner, _, _ = make(cluster, failing_while_set(cluster), annotations=grafana)

    assert runner.run(scenario()).passed

    assert grafana.opened == [("C12 Payment provider failures", ["chaos", "C12"])]  # the id and name, not the switch
    assert grafana.closed == [7]
    marks = [c for c in cluster.calls if c in ("mark_start", "set_env", "unset_env", "mark_end")]
    assert marks == ["mark_start", "set_env", "unset_env", "mark_end"]  # the band covers the whole fault


def test_an_error_while_broken_still_closes_the_mark() -> None:
    cluster = FakeCluster()
    cluster.fail_on = "set_env"
    grafana = FakeAnnotations(cluster.calls)
    runner, _, _ = make(cluster, lambda: 0.0, annotations=grafana)

    assert not runner.run(scenario()).passed
    assert grafana.closed == [7]


def test_grafana_down_changes_nothing_but_a_log_line() -> None:
    cluster = FakeCluster()
    lines: list[str] = []
    runner, _, _ = make(
        cluster, failing_while_set(cluster), annotations=FakeAnnotations(cluster.calls, down=True), log=lines.append
    )

    result = runner.run(scenario())

    assert result.passed, result.errors  # the dashboards are only a picture
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]
    assert any("isn't marked" in line for line in lines)
    assert "mark_end" not in cluster.calls  # no id to close


def test_nothing_is_marked_when_nothing_is_injected() -> None:
    cluster = FakeCluster()
    grafana = FakeAnnotations(cluster.calls)
    runner, _, _ = make(cluster, lambda: 7.0, annotations=grafana)  # already above: refused before the fault

    runner.run(scenario())

    assert grafana.opened == [] and "mark_start" not in cluster.calls
