"""The command line's own part (run.py): whose shoppers, how long a fault stays in, and what Ctrl+C leaves behind.
A real run's modules are imported inside main(), so the stand-ins below take their places first."""

from __future__ import annotations

import signal
from collections.abc import Callable, Iterator
from functools import partial

import pytest
from fakes import FakeClock, FakeCluster, FakePrometheus, FakeTraffic

import run
from opspilot_chaos.runner import Runner

REAL_RUN = ["--prometheus", "http://prometheus", "--shop", "http://shop", "--cooldown", "0"]


class Shop:
    """A fake shop with a fake clock behind run.py. `at`: what somebody else does to the shop, and when."""

    def __init__(self) -> None:
        self.cluster, self.clock, self.traffic = FakeCluster(), FakeClock(), FakeTraffic()
        self.at: dict[float, Callable[[], object]] = {}

    def redis_is_down(self) -> float:
        return 1.0 if self.redis() == 0 else 0.0

    def redis(self) -> int:
        return self.cluster.replica_counts[("StatefulSet", "redis")]

    def scale_redis(self, replicas: int) -> None:
        self.cluster.replica_counts[("StatefulSet", "redis")] = replicas

    def sleep(self, seconds: float) -> None:
        self.clock.sleep(seconds)
        for when in [w for w in self.at if w <= self.clock.t]:
            self.at.pop(when)()


def as_in_a_terminal() -> None:
    """How a new process finds its signals. Not how pytest finds them when it runs in the background: ignored."""
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_DFL)


@pytest.fixture
def shop(monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    shop = Shop()
    monkeypatch.setattr("opspilot_chaos.cluster.KubeCluster", lambda: shop.cluster)
    monkeypatch.setattr("opspilot_chaos.prom.HttpPrometheus", lambda _url: FakePrometheus(shop.redis_is_down))
    monkeypatch.setattr("opspilot_chaos.traffic.LocustTraffic", lambda _dir, _host: shop.traffic)
    monkeypatch.setattr("opspilot_chaos.shop.order_once", lambda _host: "CONFIRMED")
    monkeypatch.setattr(run, "Runner", partial(Runner, sleep=shop.sleep, now=shop.clock.now))
    before = {stop: signal.getsignal(stop) for stop in run.STOPS}
    as_in_a_terminal()
    yield shop
    for stop, handler in before.items():
        signal.signal(stop, handler)


def test_an_ordinary_run_brings_its_shoppers_and_keeps_the_fault_in_for_its_duration(shop: Shop) -> None:
    assert run.main(["--scenario", "C09", *REAL_RUN]) == 0
    assert shop.traffic.started == [5] and shop.traffic.stopped == 1
    assert shop.clock.t == 60 and shop.redis() == 1


def test_a_shop_with_shoppers_gets_no_more_of_them(shop: Shop) -> None:
    assert run.main(["--scenario", "C09", "--shop-has-shoppers", *REAL_RUN]) == 0
    assert shop.traffic.started == [] and shop.redis() == 1


def test_until_repaired_ends_once_somebody_starts_redis_again(shop: Shop, capsys: pytest.CaptureFixture[str]) -> None:
    shop.at[400] = lambda: shop.scale_redis(1)  # what the executor does with an approved plan
    assert run.main(["--scenario", "C09", "--until-repaired", *REAL_RUN]) == 0
    assert 400 <= shop.clock.t <= 430  # noticed at the next look, not after half an hour
    assert "C09: repaired by somebody" in capsys.readouterr().out


def test_until_repaired_takes_the_fault_out_itself_when_its_time_is_up(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run.main(["--scenario", "C09", "--until-repaired", "--watch-at-most", "900", *REAL_RUN]) == 0
    assert shop.clock.t == 900 and shop.redis() == 1
    assert "C09: repaired by nobody" in capsys.readouterr().out


@pytest.mark.parametrize("stop", run.STOPS)
def test_a_stop_takes_the_fault_out_and_says_so(
    shop: Shop, capsys: pytest.CaptureFixture[str], stop: signal.Signals
) -> None:
    """Ctrl+C, `kill`, a closed terminal. A second one while the fault goes out must not break into that."""
    scale = shop.cluster.scale

    def impatient(kind: str, name: str, replicas: int) -> None:
        if replicas == 1:  # the revert has begun: the person presses again
            signal.raise_signal(signal.SIGINT)
        scale(kind, name, replicas)

    shop.cluster.scale = impatient  # type: ignore[method-assign]
    shop.at[100] = lambda: signal.raise_signal(stop)
    assert run.main(["--scenario", "C09", "--until-repaired", *REAL_RUN]) == 130
    assert shop.redis() == 1 and shop.clock.t < 130 and shop.traffic.stopped == 1
    assert "C09 stopped: the fault is out again" in capsys.readouterr().out


def test_a_stop_never_claims_more_than_is_true(shop: Shop, capsys: pytest.CaptureFixture[str]) -> None:
    shop.at[30] = lambda: signal.raise_signal(signal.SIGINT)
    assert run.main(["--scenario", "C09", "--warmup-at-least", "720", *REAL_RUN]) == 130
    assert "scale" not in shop.cluster.calls and "no fault was in yet" in capsys.readouterr().out

    as_in_a_terminal()
    shop.at[shop.clock.t + 60] = lambda: setattr(shop.cluster, "fail_on", "scale") or signal.raise_signal(signal.SIGINT)
    assert run.main(["--scenario", "C09", "--until-repaired", *REAL_RUN]) == 130
    said = capsys.readouterr().out
    assert "revert failed" in said and "out again" not in said


def test_under_nohup_a_closed_terminal_stops_nothing(shop: Shop) -> None:
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # what nohup does
    shop.at[30] = lambda: signal.raise_signal(signal.SIGHUP)
    assert run.main(["--scenario", "C09", *REAL_RUN]) == 0


def test_a_stand_in_or_a_person_but_not_both(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as no:
        run.main(["--scenario", "C09", "--remediate", "--until-repaired", *REAL_RUN])
    assert no.value.code == 2 and "either a stand-in" in capsys.readouterr().err


def test_the_dry_run_tells_both(capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["--scenario", "C09", "--dry-run", "--shop-has-shoppers", "--until-repaired"]) == 0
    said = capsys.readouterr().out
    assert "load: none of its own" in said and "in until somebody repairs it (at most 1800 s)" in said
