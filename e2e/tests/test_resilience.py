"""A part of the shop goes away and comes back: what customers see meanwhile, and what becomes of their orders. The
gateway's circuit breaker (step 2.11a), the saga's timeout (step 2.8), and a shop without its database."""

import time

import shop
from stack import Stack

OPEN = 'resilience4j_circuitbreaker_state{name="products",state="open"}'
CLOSED = 'resilience4j_circuitbreaker_state{name="products",state="closed"}'


def test_with_inventory_down_the_circuit_opens_and_it_closes_again_once_inventory_is_back(stack: Stack) -> None:
    assert shop.metric(CLOSED) == 1
    stack.stop("inventory")
    try:
        first = shop.call("GET", "/api/products/SKU-1")
        assert (first.status, first.code) == (503, "SERVICE_UNAVAILABLE")
        assert "can't be reached" in first.detail  # retried (GET), then given up
        assert first.headers["Retry-After"] == "2"

        # Each failed read was tried 4 times, and every try counts: after a few reads the circuit opens
        refused = shop.wait_until(
            lambda: "failed too often" in (a := shop.call("GET", "/api/products/SKU-1")).detail and a,
            15,
            "the products circuit to open",
        )
        assert refused.status == 503
        assert int(refused.headers["Retry-After"]) >= 1
        assert shop.metric(OPEN) == 1

        quick = shop.call("GET", "/api/products/SKU-1")
        assert quick.status == 503
        shop.measured.append(f"With the circuit open the gateway says 503 in {quick.seconds * 1000:.0f} ms")
        assert quick.seconds < 0.1  # refused at once: inventory isn't even tried
    finally:
        stack.start("inventory")

    # After the break (5 s in these tests) the breaker lets 3 test reads through. They find inventory well, and it
    # closes again. Only reads decide (each poll is one); looking at the metrics doesn't go through the breaker.
    shop.wait_until(
        lambda: shop.call("GET", "/api/products/SKU-1").status == 200 and shop.metric(CLOSED) == 1,
        40,
        "products answering and the circuit closed",
    )


def test_an_order_nobody_reserves_stock_for_is_cancelled_after_30_seconds(stack: Stack) -> None:
    before = shop.on_the_shelf("SKU-7")
    stack.stop("inventory")
    try:
        placed = time.monotonic()
        order_id = shop.place_order(("SKU-7", 1))  # taken all the same: order-service needs nobody for that
        order = shop.wait_for_outcome(order_id, timeout=45)
        assert (order["status"], order["cancelReason"]) == ("CANCELLED", "TIMEOUT")
        assert 29 < time.monotonic() - placed < 42  # 30 s, the next look of the timeout job (5 s), and the poll
    finally:
        stack.start("inventory")

    # Back again, inventory finds both messages waiting: it holds the stock and gives it back
    stack["inventory"].wait_for_log(rf"Released 1 reservation\(s\) for order {order_id}", timeout=30)
    assert shop.on_the_shelf("SKU-7") == before
    # Payment only heard "the stock is held" and charged. order-service sees money for a cancelled order and has it
    # paid back (ADR 0006)
    shop.wait_until(
        lambda: [p["status"] for p in shop.payments_for(order_id)] == ["REFUNDED"], 30, "the late payment paid back"
    )


def test_without_its_database_the_shop_says_try_again_and_recovers_by_itself(stack: Stack) -> None:
    order_id = shop.place_order(("SKU-404", 1))
    shop.wait_for_outcome(order_id)
    stack.stop_database()
    time.sleep(1)  # a connection used in the last half second is not tested first: that request would get a 500
    slowest = 0.0
    try:
        for method, path, body in (
            ("GET", f"/api/orders/{order_id}", None),
            ("GET", "/api/orders", None),
            ("POST", "/api/orders", shop.order_for(("SKU-404", 1))),
            ("GET", "/api/products", None),
        ):
            answer = shop.call(method, path, body)
            assert (answer.status, answer.code) == (503, "SERVICE_UNAVAILABLE"), f"{method} {path}"
            assert answer.headers["Retry-After"] == "2"
            assert answer.headers["X-Service-Version"] in ("v1", "stock-1.0.0")  # the service says so itself...
            assert answer.seconds < 2  # ...before the gateway gives up on it (504)
            slowest = max(slowest, answer.seconds)
        shop.measured.append(f"Without its database the shop says 503 after {slowest:.1f} s at most")
    finally:
        stack.start_database()

    shop.wait_until(
        lambda: shop.call("GET", f"/api/orders/{order_id}").status == 200,
        20,
        "orders readable again, without a restart",
    )
