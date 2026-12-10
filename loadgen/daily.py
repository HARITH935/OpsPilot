"""The daily load (step 8.1a, ADR 0021): one day of shop traffic, for the anomaly detector to learn what normal is.

Run it instead of locustfile.py: `uv run locust -f daily.py --headless` (README.md). The same shoppers, but a load
shape, which Locust asks every second how many shoppers should be running, moves them through a day:
- the number of shoppers follows a smooth wave: 5 at 03:00, 60 at 15:00;
- order lists come and go in three smooth waves: PENDING around 05:30 (~11 shoppers, as in C03), CONFIRMED around the
  15:00 peak (60 shoppers, 3 in 4 requests a list: C06's load), PENDING again around 21:30 (~29 shoppers);
- between the waves nobody lists orders, and the status only changes there, so nothing ever jumps.
Every load a chaos scenario uses happens somewhere in this day. Otherwise the detector would learn a narrower
"normal" and fire on a scenario's own shopping before its fault is even in.

LOADGEN_DAY_OFFSET (hours, 0 to below 24): where in the day the run starts. The normal-traffic workflow plays one day
as 5 slices side by side, each from its own offset. LOADGEN_DAY_HOURS (default 24): how long it runs, then it stops.
Local runs only (not --processes): the shape turns a setting that the shoppers of this same process read.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

# The order-list task has to be in the mix for the waves to have something to turn. 40, as in C06: at a wave's peak
# 40 of 53 tasks list orders. Set before locustfile.py reads it, and only if nobody chose another weight.
os.environ.setdefault("LOADGEN_ORDER_LIST_WEIGHT", "40")

from locust import LoadTestShape  # noqa: E402 (after the setting above, on purpose)

import locustfile  # noqa: E402
from locustfile import AnonymousShopper, LoggedInShopper  # noqa: E402, F401 (Locust runs the shoppers it finds here)

QUIET, BUSY = 5, 60  # shoppers at 03:00 and at 15:00: the fewest and the most a scenario uses (C11, C06)
TASKS_WITHOUT_LISTS = 13  # browse 5, view a product 5, order 1, check an order 2 (locustfile.py)
SPAWN_RATE = 1.0  # shoppers started or stopped per second when the number changes (a few a minute, at most)


@dataclass(frozen=True)
class Wave:
    status: str  # which orders are listed
    start: float  # hour of the day it begins
    end: float  # hour it is over
    peak: float  # share of all requests that are order lists, in its middle


WAVES = (
    Wave("PENDING", 3.5, 7.5, 0.19),  # 3 of 16 requests, as C03 (~11 shoppers at 05:30); 03:00 itself stays quiet
    Wave("CONFIRMED", 11.0, 19.0, 0.75),  # 40 of 53, as C06 (60 shoppers at 15:00)
    Wave("PENDING", 19.5, 23.5, 0.19),  # the same light lists with more traffic around them (~29 shoppers)
)


@dataclass(frozen=True)
class Moment:
    shoppers: int
    list_share: float  # of all requests, the share that are order lists
    list_status: str


def moment(hour: float) -> Moment:
    """The shop at this hour of the day (any number: 25.5 is 01:30 of the next day)."""
    h = hour % 24
    # A cosine wave: lowest at 03:00, highest 12 hours later; no corners, so the number never jumps
    shoppers = round(QUIET + (BUSY - QUIET) * (1 - math.cos(2 * math.pi * (h - 3) / 24)) / 2)
    for wave in WAVES:
        if wave.start <= h < wave.end:
            # sin² rises from 0 to 1 and back to 0 across the wave: it starts and ends at "no lists", smoothly
            share = wave.peak * math.sin(math.pi * (h - wave.start) / (wave.end - wave.start)) ** 2
            return Moment(shoppers, share, wave.status)
    return Moment(shoppers, 0.0, "PENDING")  # between waves: no lists, so the status doesn't matter


def turn_share(list_share: float, weight: int) -> float:
    """From "this share of all requests are order lists" to "this share of the list task's turns really list".
    A turn that doesn't list browses instead (locustfile.py), so each turn is still one request."""
    if weight <= 0:
        raise ValueError("the order-list task isn't in the mix (LOADGEN_ORDER_LIST_WEIGHT must be above 0)")
    of_turns = weight / (TASKS_WITHOUT_LISTS + weight)  # the list task's share of all turns
    return min(1.0, list_share / of_turns)


def _hours(name: str, default: str) -> float:
    raw = os.environ.get(name, default)
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"{name}={raw!r} is not a number of hours") from None


class DailyShape(LoadTestShape):
    def __init__(self) -> None:
        super().__init__()
        # Read when Locust starts: a bad value stops the run at once, before any shopper does anything
        self.offset = _hours("LOADGEN_DAY_OFFSET", "0")
        if not 0 <= self.offset < 24:
            raise ValueError(f"LOADGEN_DAY_OFFSET={self.offset} must be an hour of the day: from 0 to below 24")
        self.hours = _hours("LOADGEN_DAY_HOURS", "24")
        if not 0 < self.hours <= 24 * 7:
            raise ValueError(f"LOADGEN_DAY_HOURS={self.hours} must be above 0 and at most 168 (a week)")
        self.weight = locustfile.ORDER_LIST_WEIGHT
        turn_share(0.0, self.weight)  # the same check, now rather than at the first tick

    def tick(self) -> tuple[int, float] | None:
        run_time = self.get_run_time()  # seconds since the start
        if run_time >= self.hours * 3600:
            return None  # the slice is played: Locust stops
        now = moment(self.offset + run_time / 3600)
        locustfile.ORDER_LISTS.share = turn_share(now.list_share, self.weight)
        locustfile.ORDER_LISTS.status = now.list_status
        return now.shoppers, SPAWN_RATE
