"""The daily load (daily.py, step 8.1a, ADR 0021): one day of traffic for the anomaly detector to learn from.

daily.py and locustfile.py read their settings when they are loaded, so each test loads fresh copies with its own
environment (as test_order_list.py does).
"""

import importlib
import sys
from collections.abc import Callable
from types import ModuleType

import pytest

SETTINGS = ("LOADGEN_ORDER_LIST_WEIGHT", "LOADGEN_ORDER_LIST_STATUS", "LOADGEN_DAY_OFFSET", "LOADGEN_DAY_HOURS")
MINUTES_OF_A_DAY = [m / 60 for m in range(24 * 60 + 1)]  # 00:00, 00:01, ... 24:00 (= the next day's 00:00)


def load(monkeypatch: pytest.MonkeyPatch, name: str, **env: str) -> ModuleType:
    for setting in SETTINGS:
        # set, then delete: so pytest puts back what was there, even what daily.py itself sets with setdefault
        monkeypatch.setenv(setting, "-")
        monkeypatch.delenv(setting)
    for setting, value in env.items():
        monkeypatch.setenv(setting, value)
    sys.modules.pop("daily", None)  # forget the copies an earlier test loaded
    sys.modules.pop("locustfile", None)
    return importlib.import_module(name)


@pytest.fixture
def daily(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return load(monkeypatch, "daily")


def test_the_day_goes_from_5_shoppers_at_night_to_60_in_the_afternoon(daily: ModuleType) -> None:
    night, peak = daily.moment(3), daily.moment(15)
    assert (night.shoppers, night.list_share) == (5, 0.0)
    assert peak.shoppers == 60
    assert peak.list_status == "CONFIRMED"
    assert peak.list_share == pytest.approx(0.75)
    assert all(5 <= daily.moment(h).shoppers <= 60 for h in MINUTES_OF_A_DAY)


def test_nothing_jumps_from_one_minute_to_the_next(daily: ModuleType) -> None:
    # A jump would be an "anomaly" baked into normal: the detector would learn to shrug at sudden changes
    day = [daily.moment(h) for h in MINUTES_OF_A_DAY]
    for before, after in zip(day, day[1:], strict=False):
        assert abs(after.shoppers - before.shoppers) <= 1
        assert abs(after.list_share - before.list_share) <= 0.01
        if after.list_status != before.list_status:
            # the status only changes at the edge of a wave, where (next to) nobody lists orders: below 0.1 %
            assert before.list_share < 0.001
            assert after.list_share < 0.001
    assert day[-1] == day[0]  # 24:00 is 00:00: the next day carries on without a seam


def test_every_scenario_load_happens_somewhere_in_the_day(daily: ModuleType) -> None:
    day = [daily.moment(h) for h in MINUTES_OF_A_DAY]

    def happens(check: Callable[..., bool]) -> bool:
        return any(check(m) for m in day)

    assert happens(lambda m: m.shoppers == 5 and m.list_share == 0)  # most scenarios: 5 shoppers, no lists
    assert happens(lambda m: m.shoppers <= 12 and m.list_status == "PENDING" and m.list_share >= 0.15)  # C03
    assert happens(lambda m: 18 <= m.shoppers <= 22 and m.list_share <= 0.07)  # C07: 20 shoppers, no lists
    assert happens(lambda m: m.shoppers == 60 and m.list_status == "CONFIRMED" and m.list_share >= 0.74)  # C06


def test_a_share_of_requests_becomes_a_share_of_the_list_tasks_turns(daily: ModuleType) -> None:
    # weight 40: 40 of 53 turns are the list task; for 3 in 4 requests to be lists, nearly every one of them lists
    assert daily.turn_share(0.75, 40) == pytest.approx(0.75 / (40 / 53))
    assert daily.turn_share(0.19, 40) == pytest.approx(0.19 / (40 / 53))
    assert daily.turn_share(0.0, 40) == 0.0
    assert daily.turn_share(0.75, 3) == 1.0  # with weight 3 the most it can do is list on every turn
    with pytest.raises(ValueError, match="LOADGEN_ORDER_LIST_WEIGHT"):
        daily.turn_share(0.19, 0)


def test_the_daily_load_puts_the_list_task_in_the_mix(monkeypatch: pytest.MonkeyPatch) -> None:
    load(monkeypatch, "daily")
    shoppers = sys.modules["locustfile"].AnonymousShopper
    assert [t.__name__ for t in shoppers.tasks].count("list_orders") == 40
    load(monkeypatch, "daily", LOADGEN_ORDER_LIST_WEIGHT="10")  # someone else's choice is kept
    assert sys.modules["locustfile"].ORDER_LIST_WEIGHT == 10


def test_the_shape_plays_its_slice_of_the_day(monkeypatch: pytest.MonkeyPatch) -> None:
    daily = load(monkeypatch, "daily", LOADGEN_DAY_OFFSET="9.6", LOADGEN_DAY_HOURS="5")
    lists = sys.modules["locustfile"].ORDER_LISTS
    shape = daily.DailyShape()
    clock = {"now": 0.0}
    monkeypatch.setattr(shape, "get_run_time", lambda: clock["now"])

    assert shape.tick() == (daily.moment(9.6).shoppers, daily.SPAWN_RATE)  # starts at 09:36, not at midnight
    assert lists.share == 0.0  # 09:36 is between waves

    clock["now"] = 5.4 * 3600  # 15:00, the CONFIRMED peak... but the slice is only 5 hours long
    assert shape.tick() is None  # so Locust stops

    clock["now"] = 4 * 3600  # 13:36, inside the CONFIRMED wave
    now = daily.moment(13.6)
    assert shape.tick() == (now.shoppers, daily.SPAWN_RATE)
    assert lists.status == "CONFIRMED"
    assert lists.share == pytest.approx(daily.turn_share(now.list_share, 40))
    assert 0 < lists.share < 1


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("LOADGEN_DAY_OFFSET", "24", "an hour of the day"),
        ("LOADGEN_DAY_OFFSET", "-1", "an hour of the day"),
        ("LOADGEN_DAY_OFFSET", "nine", "not a number"),
        ("LOADGEN_DAY_HOURS", "0", "above 0"),
        ("LOADGEN_DAY_HOURS", "200", "a week"),
    ],
)
def test_a_bad_setting_stops_the_start(monkeypatch: pytest.MonkeyPatch, setting: str, value: str, message: str) -> None:
    daily = load(monkeypatch, "daily", **{setting: value})
    with pytest.raises(ValueError, match=message):
        daily.DailyShape()


class FakeShopper:
    """Stands in for a shopper: records the requests the tasks would send."""

    def __init__(self, module: ModuleType) -> None:
        self.module = module
        self.requests: list[tuple[str, str, object]] = []

    def call(self, method: str, path: str, expected: int, name: str | None = None, **kwargs: object) -> None:
        self.requests.append((method, path, kwargs.get("params")))

    def browse_catalogue(self) -> None:
        self.module.Shopper.browse_catalogue(self)


def test_a_list_turn_browses_instead_when_the_share_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    module = load(monkeypatch, "locustfile", LOADGEN_ORDER_LIST_WEIGHT="5", LOADGEN_ORDER_LIST_STATUS="CONFIRMED")
    shopper = FakeShopper(module)

    assert module.ORDER_LISTS.share == 1.0  # everyone but the daily load: lists on every turn, as before
    module.Shopper.list_orders(shopper)
    assert shopper.requests[-1] == ("GET", "/api/orders", {"status": "CONFIRMED", "page": 0, "size": 20})

    module.ORDER_LISTS.status = "PENDING"  # as the daily shape turns it during the run
    module.Shopper.list_orders(shopper)
    assert shopper.requests[-1] == ("GET", "/api/orders", {"status": "PENDING", "page": 0, "size": 20})

    module.ORDER_LISTS.share = 0.0
    module.Shopper.list_orders(shopper)
    assert shopper.requests[-1] == ("GET", "/api/products", {"page": 0, "size": 10})  # still one request
