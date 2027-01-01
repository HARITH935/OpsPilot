"""The bad release (ADR 0048), as anyone would use it: `make bad-release`, a while of traffic, `make rollback`.

The experiment runs once (the fixture `seen`); each test then looks at one side of what was seen. Most requests go to
order-service itself: the gateway lets one caller send 10 a second, and its circuit breaker would hide some failures.
"""

import re
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from uuid import uuid4

import pytest

import shop
from stack import Stack

EACH = 1_000  # reads, and as many orders. By chance alone a share of 30 % is then outside 25-35 % once in 2,000 times
BREAKER_CLOSED = 'resilience4j_circuitbreaker_state{name="orders",state="closed"}'
# For the crowd: an order for a product that doesn't exist is taken and then cancelled. It uses up no stock, and a
# thousand of them don't wait for a thousand payments
UNKNOWN_PRODUCT = shop.order_for(("SKU-404", 1))


@dataclass
class Seen:
    reads: list[shop.Answer] = field(default_factory=list)
    orders: list[shop.Answer] = field(default_factory=list)
    others: list[shop.Answer] = field(default_factory=list)  # the order requests behind the next two
    tries: dict[str, list[shop.Answer]] = field(default_factory=dict)  # per key: until one worked
    followed: dict = field(default_factory=dict)  # an order placed during the bad release, and how it ended
    customer: list[shop.Answer] = field(default_factory=list)  # reads through the gateway
    unaffected: list[shop.Answer] = field(default_factory=list)  # products, health, metrics
    log: str = ""
    counted: int = 0  # the failures in the service's own metrics
    status: str = ""  # what `make fault-status` said
    # ... and after the rollback:
    replays: dict[str, shop.Answer] = field(default_factory=dict)  # each key once more
    new_orders: int = 0
    later_status: str = ""
    later: list[shop.Answer] = field(default_factory=list)


def ask(method: str, path: str, body: dict | None = None, key: str | None = None) -> shop.Answer:
    headers = {"Idempotency-Key": key} if key else None
    return shop.call(method, path, body, base=shop.ORDER_SERVICE, headers=headers)


def order_until_taken(body: dict, key: str | None = None) -> list[shop.Answer]:
    answers = [ask("POST", "/api/orders", body, key)]
    while answers[-1].status != 202:
        assert len(answers) < 50, f"still not taken: {answers[-1].status} {answers[-1].body}"
        answers.append(ask("POST", "/api/orders", body, key))
    return answers


def crowd(order_id: str, times: int) -> tuple[list[shop.Answer], list[shop.Answer]]:
    """`times` reads of this order and `times` new orders, in turn, from 8 customers at once."""
    with ThreadPoolExecutor(8) as customers:
        answers = list(
            customers.map(
                lambda turn: (
                    ask("GET", f"/api/orders/{order_id}") if turn % 2 else ask("POST", "/api/orders", UNKNOWN_PRODUCT)
                ),
                range(2 * times),
            )
        )
    return answers[1::2], answers[0::2]


def follow(order_id: str, answers: list[shop.Answer]) -> dict:
    """The order's end, asked for until an answer tells it: 3 in 10 questions fail."""

    def look() -> dict | None:
        answers.append(ask("GET", f"/api/orders/{order_id}"))
        found = answers[-1]
        return found.body if found.status == 200 and found.body["status"] in shop.DECIDED else None

    return shop.wait_until(look, 25, f"order {order_id} decided during the bad release")


def failures_in_the_metrics() -> int:
    return sum(
        int(float(line.rsplit(" ", 1)[1]))
        for line in shop.metrics_page(shop.ORDER_SERVICE).splitlines()
        if line.startswith("http_server_requests_seconds_count{")
        and all(label in line for label in ('release="v2-bad"', 'status="500"', 'uri="/api/orders'))
    )


@pytest.fixture(scope="module")
def seen(stack: Stack) -> Iterator[Seen]:
    seen = Seen()
    orders_before = shop.count_orders()
    try:
        stack.make("bad-release")
        seen.others = order_until_taken(shop.order_for(("SKU-9", 1)))
        order_id = seen.others[-1].body["orderId"]
        seen.reads, seen.orders = crowd(order_id, EACH)
        seen.followed = follow(order_id, seen.others)
        for key in (str(uuid4()) for _ in range(30)):
            seen.tries[key] = order_until_taken(UNKNOWN_PRODUCT, key)
        for _ in range(50):
            seen.customer.append(shop.call("GET", f"/api/orders/{order_id}"))
            seen.unaffected.append(shop.call("GET", "/api/products/SKU-1"))
            seen.unaffected.append(ask("GET", "/actuator/health/readiness"))
            seen.unaffected.append(ask("GET", "/actuator/prometheus"))
        seen.log = stack["order"].log()
        seen.counted = failures_in_the_metrics()
        seen.status = stack.make("fault-status")
    finally:
        stack.make("rollback")
    seen.replays = {key: ask("POST", "/api/orders", UNKNOWN_PRODUCT, key) for key in seen.tries}
    seen.new_orders = shop.count_orders() - orders_before
    later_reads, later_orders = crowd(order_id, 150)
    seen.later = later_reads + later_orders
    seen.later_status = stack.make("fault-status")
    yield seen
    # The gateway may still refuse order requests because of all the failures: wait until it asks the service again
    shop.wait_until(
        lambda: shop.call("GET", "/api/orders?size=1").status == 200 and shop.metric(BREAKER_CLOSED) == 1,
        40,
        "the orders circuit closed",
    )


def test_release_v1_fails_nothing(stack: Stack) -> None:
    reads, orders = crowd(shop.place_order(("SKU-404", 1)), 150)
    assert Counter(a.status for a in reads + orders) == {200: 150, 202: 150}


def test_about_3_in_10_reads_and_3_in_10_orders_fail(seen: Seen) -> None:
    for what, answers, good in (("reads", seen.reads, 200), ("new orders", seen.orders, 202)):
        failed = [a for a in answers if a.status != good]
        shop.measured.append(f"The bad release failed {len(failed)} of {len(answers)} {what}")
        assert {(a.status, a.code, a.detail) for a in failed} == {
            (500, "ORDER_SERVICE_ERROR", "Order service failed to handle the request")
        }
        assert 0.25 <= len(failed) / len(answers) <= 0.35


def test_every_answer_names_the_bad_release(seen: Seen) -> None:
    assert {a.headers["X-Service-Version"] for a in seen.reads + seen.orders} == {"v2-bad"}


def test_a_failed_order_was_never_made_and_its_key_is_still_free(seen: Seen) -> None:
    assert any(len(answers) > 1 for answers in seen.tries.values())  # some did fail first
    for key, answers in seen.tries.items():
        assert answers[-1].headers["Idempotent-Replayed"] is None  # the try that worked made the order...
        assert seen.replays[key].headers["Idempotent-Replayed"] == "true"  # ...and the key belongs to it
        assert seen.replays[key].body["orderId"] == answers[-1].body["orderId"]

    taken = sum(a.status == 202 for a in seen.orders + seen.others + [a for t in seen.tries.values() for a in t])
    assert seen.new_orders == taken


def test_an_order_that_was_taken_still_finishes(seen: Seen) -> None:
    assert seen.followed["status"] == "CONFIRMED"


def test_a_customer_sees_the_failures_or_the_gateways_pause(seen: Seen) -> None:
    kinds = Counter((a.status, a.code) for a in seen.customer)
    assert kinds[(200, "")] and kinds[(500, "ORDER_SERVICE_ERROR")]
    # After too many failures the gateway stops asking for a while (its circuit breaker). Nothing else happens
    assert set(kinds) <= {(200, ""), (500, "ORDER_SERVICE_ERROR"), (503, "SERVICE_UNAVAILABLE")}


def test_products_health_and_metrics_are_not_affected(seen: Seen) -> None:
    assert Counter(a.status for a in seen.unaffected) == {200: 150}


def test_log_and_metrics_count_the_failures_by_release(seen: Seen) -> None:
    asked = seen.reads + seen.orders + seen.others + seen.customer + [a for t in seen.tries.values() for a in t]
    warm_up = re.search(r"Warm-up: \d+ requests answered, (\d+) failed", seen.log)  # its requests to itself fail too
    failures = sum(a.code == "ORDER_SERVICE_ERROR" for a in asked) + int(warm_up.group(1))
    assert seen.counted == failures

    lines = [line for line in seen.log.splitlines() if "error_code=ORDER_SERVICE_ERROR" in line]
    assert len(lines) == failures
    assert all("release=v2-bad" in line for line in lines)
    assert any("OrderController.getOrder failed to handle the request (GET /api/orders/{id})" in line for line in lines)


def test_make_fault_status_says_which_release_runs_and_how_it_does(seen: Seen) -> None:
    assert "release v2-bad" in seen.status
    assert 25 <= int(re.search(r"\((\d+) %\)", seen.status).group(1)) <= 35
    assert "release v1" in seen.later_status
    assert "(0 %)" in seen.later_status


def test_after_the_rollback_nothing_fails_any_more(seen: Seen) -> None:
    assert Counter(a.status for a in seen.later) == {200: 150, 202: 150}
    assert {a.headers["X-Service-Version"] for a in seen.later} == {"v1"}
