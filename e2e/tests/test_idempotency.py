"""The Idempotency-Key: a customer who presses "Place order" again, because the first answer got lost, buys once."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import shop
from stack import Stack


def order_with_key(key: str, *items: tuple[str, int], base: str = shop.GATEWAY) -> shop.Answer:
    return shop.call("POST", "/api/orders", shop.order_for(*items), base=base, headers={"Idempotency-Key": key})


def test_the_same_key_again_gives_the_first_order_back(stack: Stack) -> None:
    stock, reserved = shop.stock("SKU-8")
    orders_before = shop.count_orders()
    key = str(uuid4())

    first = order_with_key(key, ("SKU-8", 1))
    at_once = order_with_key(key, ("SKU-8", 1))
    assert shop.wait_for_outcome(first.body["orderId"])["status"] == "CONFIRMED"
    when_it_is_over = order_with_key(key, ("SKU-8", 1))

    assert first.headers["Idempotent-Replayed"] is None
    for again in (at_once, when_it_is_over):
        assert again.status == 202
        assert again.body["orderId"] == first.body["orderId"]
        assert again.headers["Idempotent-Replayed"] == "true"
    assert shop.count_orders() == orders_before + 1
    shop.wait_for_stock("SKU-8", (stock - 1, reserved))  # one unit left, not three

    another_order = order_with_key(key, ("SKU-8", 2))  # a mistake in the client, not a second try
    assert (another_order.status, another_order.code) == (422, "IDEMPOTENCY_KEY_REUSED")


def test_twenty_requests_with_one_key_at_the_same_moment_make_one_order(stack: Stack) -> None:
    orders_before = shop.count_orders()
    key = str(uuid4())
    with ThreadPoolExecutor(20) as customers:  # at the service: the gateway lets one caller send only 10 a second
        answers = list(customers.map(lambda _: order_with_key(key, ("SKU-404", 1), base=shop.ORDER_SERVICE), range(20)))

    assert [a.status for a in answers] == [202] * 20
    assert len({a.body["orderId"] for a in answers}) == 1
    assert sum(a.headers["Idempotent-Replayed"] is None for a in answers) == 1  # one made it, 19 got it back
    assert shop.count_orders() == orders_before + 1


def test_a_key_has_1_to_128_letters_digits_or_a_few_signs(stack: Stack) -> None:
    for key in ("", "two words", "x" * 129):
        answer = order_with_key(key, ("SKU-404", 1))
        assert (answer.status, answer.code) == (400, "VALIDATION_ERROR"), key
    assert order_with_key(f"{uuid4()}_a.b:" + "x" * 87, ("SKU-404", 1)).status == 202  # 128
