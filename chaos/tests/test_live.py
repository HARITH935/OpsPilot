"""The live lab (12.7, ADR 0040): one fault at a time, in until repaired or its time is up, nothing left behind."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest
from fakes import FakeClock, FakeCluster, FakePrometheus

from opspilot_chaos import scenario
from opspilot_chaos.live import LiveLab, Refused, Repaired, Run

ALL = scenario.load_all()  # the real files: what a visitor could really start
SWITCH = "CHAOS_ORDER_ERROR_RATE"  # C05's fault, on order-service


def errors_while_set(cluster: FakeCluster) -> Callable[[], float]:
    return lambda: 0.3 if SWITCH in cluster.env["order-service"] else 0.0


class Shop:
    """A lab on a fake shop with a fake clock. The run happens at once, inside start()."""

    def __init__(self, rule: Callable[[FakeCluster], Callable[[], float | None]] = errors_while_set) -> None:
        self.cluster, self.clock = FakeCluster(), FakeClock()
        self.cluster.env["inventory-service"] = {"DB_USERNAME": None}
        self.at: dict[float, Callable[[], object]] = {}  # what somebody else does to the shop, and when
        self.waiting: list[Callable[[], None]] = []  # runs not begun yet, when `hold_back`
        self.hold_back = False
        self.lab = LiveLab(
            self.cluster,
            FakePrometheus(rule(self.cluster)),
            ALL,
            now=self.clock.now,
            sleep=self._sleep,
            background=lambda work: self.waiting.append(work) if self.hold_back else work(),
        )

    def _sleep(self, seconds: float) -> None:
        self.clock.sleep(seconds)
        for when in [w for w in self.at if w <= self.clock.t]:
            self.at.pop(when)()

    def start(self, which: str = "C05", user: str = "github:a", address: str = "10.0.0.1") -> Run:
        return self.lab.start(which, user, address)

    def roll_back(self) -> None:
        """What the executor does with an approved plan: the pod template from before the fault."""
        self.cluster.env["order-service"].pop(SWITCH)


def test_a_fault_nobody_repairs_goes_out_when_its_time_is_up() -> None:
    shop = Shop()
    before = dict(shop.cluster.env["order-service"])
    shop.start()
    run = shop.lab.current()
    assert run is not None and (run.state, run.repaired, run.problem) == ("done", False, None)
    assert run.fault_in_at and run.fault_out_at
    assert shop.clock.t >= 1200  # 20 min, not the 60 s of a benchmark run
    assert shop.cluster.env["order-service"] == before


def test_a_rollback_ends_the_run_at_once() -> None:
    shop = Shop()
    shop.at[300] = shop.roll_back
    shop.start()
    run = shop.lab.current()
    assert run is not None and (run.state, run.repaired) == ("done", True)
    assert 300 <= shop.clock.t <= 360  # noticed at the next look, 30 s later at most
    assert SWITCH not in shop.cluster.env["order-service"]


def test_a_rollback_approved_too_late_brings_the_fault_back_only_until_the_next_look() -> None:
    """A rollback puts back the revision before. Once the lab took its fault out, that is the one WITH the fault."""
    shop = Shop()
    shop.start()
    shop.cluster.env["order-service"][SWITCH] = "0.3"
    assert shop.lab.sweep() == [f"{SWITCH} on order-service"]
    assert SWITCH not in shop.cluster.env["order-service"]
    assert shop.lab.sweep() == []  # and nothing else is touched


def test_the_look_for_leftovers_takes_out_experiments_but_leaves_real_settings_alone() -> None:
    shop = Shop()
    shop.cluster.chaos["c04-1-7"] = ("NetworkChaos", {})
    shop.cluster.env["payment-service"]["PAYMENT_FAILURE_RATE"] = "0.01"  # somebody's own value, not C12's 0.5
    assert shop.lab.sweep() == ["NetworkChaos c04-1-7"]
    assert shop.cluster.chaos == {}
    assert shop.cluster.env["payment-service"]["PAYMENT_FAILURE_RATE"] == "0.01"


def test_a_killed_pod_is_not_waited_for() -> None:
    shop = Shop(lambda cluster: lambda: 1.0 if cluster.chaos else 0.0)
    shop.start("C11")
    run = shop.lab.current()
    assert run is not None and (run.state, run.repaired) == ("done", False)
    assert shop.clock.t < 120 and shop.cluster.chaos == {}


def test_a_slow_network_stays_until_the_time_is_up() -> None:
    shop = Shop(lambda cluster: lambda: 9.0 if cluster.chaos else 1.0)
    shop.start("C04")
    assert shop.clock.t >= 1200 and shop.cluster.chaos == {}


def test_a_scaled_down_redis_is_repaired_once_it_has_pods_again() -> None:
    """C09, from the terminal (break.sh, ADR 0047): not a public scenario, but watched the same way."""
    cluster = FakeCluster()
    watch = Repaired(cluster, ALL["C09"])
    cluster.replica_counts[("StatefulSet", "redis")] = 0
    assert not watch.check() and not watch.by_somebody
    cluster.replica_counts[("StatefulSet", "redis")] = 1
    assert watch.check() and watch.by_somebody


def test_one_fault_at_a_time() -> None:
    shop = Shop()
    shop.hold_back = True
    first = shop.start()
    assert first.state == "checking" and first.fault_in_at is None
    with pytest.raises(Refused) as no:
        shop.start("C12", user="github:b", address="10.0.0.2")
    assert no.value.status == 409 and "Bad deploy" in no.value.detail
    shop.waiting.pop()()  # the first run goes its way
    assert shop.start("C12", user="github:b", address="10.0.0.2").scenario == "C12"  # and b's refusal cost b nothing


def test_one_start_per_person_and_per_address_every_ten_minutes() -> None:
    shop = Shop()
    shop.at[1] = shop.roll_back  # over quickly: the limit is what refuses, not the run
    shop.start()
    for user, address in (("github:a", "10.0.0.9"), ("github:z", "10.0.0.1")):  # a new address; a second account
        with pytest.raises(Refused) as no:
            shop.start(user=user, address=address)
        assert no.value.status == 429
        assert no.value.retry_after is not None and 0 < no.value.retry_after <= 600
    shop.clock.t = 599
    with pytest.raises(Refused) as no:
        shop.start()
    assert no.value.retry_after == 1
    shop.clock.t = 600
    assert shop.start().scenario == "C05"


def test_only_public_scenarios() -> None:
    shop = Shop()
    assert [s.id for s in shop.lab.public()] == ["C01", "C02", "C04", "C05", "C07", "C08", "C11", "C12"]
    for which, status in (("C03", 403), ("C09", 403), ("C99", 404), ("../C05", 404)):
        with pytest.raises(Refused) as no:
            shop.start(which)
        assert no.value.status == status
    assert shop.cluster.calls == [] and shop.lab.current() is None  # Kubernetes was never asked


def test_a_shop_that_is_not_quiet_is_not_broken_further() -> None:
    shop = Shop(lambda _cluster: lambda: 0.4)  # errors already, without any fault of ours
    shop.start()
    run = shop.lab.current()
    assert run is not None and run.state == "failed" and run.fault_in_at is None and run.fault_out_at is None
    assert run.problem is not None and run.problem.startswith("Nothing was broken")
    assert "set_env" not in shop.cluster.calls


def test_visitors_see_neither_who_started_it_nor_kubernetes_own_words() -> None:
    shop = Shop()
    shop.cluster.fail_on = "set_env"
    shop.start(user="github:a", address="10.0.0.1")
    run = shop.lab.current()
    assert run is not None and run.state == "failed"
    shown = run.model_dump_json()
    for secret in ("github:a", "10.0.0.1", "set_env failed", "RuntimeError"):
        assert secret not in shown


def test_a_pod_that_is_stopped_takes_its_fault_out_first() -> None:
    """Real threads and a real clock: Kubernetes gives the pod 30 s, so the fault must not wait for its 20 minutes."""
    cluster = FakeCluster()
    lab = LiveLab(cluster, FakePrometheus(errors_while_set(cluster)), ALL)
    lab.open()
    assert lab.alive()
    lab.start("C05", "github:a", "10.0.0.1")
    for _ in range(200):
        if (run := lab.current()) and run.state == "broken":
            break
        time.sleep(0.01)
    assert SWITCH in cluster.env["order-service"]
    began = time.monotonic()
    lab.close()
    assert time.monotonic() - began < 5
    assert SWITCH not in cluster.env["order-service"]
    assert (run := lab.current()) is not None and run.state == "failed" and run.fault_out_at is not None
    assert not lab.alive()


def test_the_look_for_leftovers_never_disturbs_a_run_that_is_going() -> None:
    cluster = FakeCluster()
    lab = LiveLab(cluster, FakePrometheus(errors_while_set(cluster)), ALL)
    with lab._shop:  # as a run holds it
        sweeper = threading.Thread(target=lab._keep_clean, daemon=True)
        cluster.env["order-service"][SWITCH] = "0.3"
        sweeper.start()
        time.sleep(0.05)
        assert SWITCH in cluster.env["order-service"]
    lab.close()
    sweeper.join(timeout=2)
    assert not sweeper.is_alive()
