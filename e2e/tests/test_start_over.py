"""`make reset`: the shop as on its first day, and the checks that need a known stock. Just before that, a look back at
every order of this run.

The reset DELETES the shop's data. On your own machine these tests are skipped unless you say E2E_RESET=true; GitHub's
machines are thrown away afterwards and always run them.
"""

import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

import shop
from stack import Stack

FIRST_DAY = {
    "SKU-1": ("Mechanical Keyboard", Decimal("89.99"), 500),
    "SKU-2": ("Wireless Mouse", Decimal("29.99"), 800),
    "SKU-3": ("USB-C Hub", Decimal("39.50"), 400),
    "SKU-4": ("4K Monitor 27-inch", Decimal("329.00"), 150),
    "SKU-5": ("Noise-Cancelling Headphones", Decimal("199.00"), 250),
    "SKU-6": ("HD Webcam", Decimal("59.90"), 300),
    "SKU-7": ("Laptop Stand", Decimal("34.95"), 600),
    "SKU-8": ("Portable SSD 1 TB", Decimal("119.00"), 350),
    "SKU-9": ("Ergonomic Office Chair", Decimal("249.00"), 100),
    "SKU-10": ("Limited Edition Desk Mat", Decimal("24.99"), 3),
}


def test_an_order_that_was_decided_never_changes_again(stack: Stack) -> None:
    for order_id, then in shop.outcomes.items():
        now = shop.order(order_id)
        assert (now["status"], now["cancelReason"]) == (then["status"], then["cancelReason"]), order_id


@pytest.fixture(scope="module")
def first_day(stack: Stack) -> None:
    if os.environ.get("E2E_RESET") != "true":
        pytest.skip("make reset deletes the shop's data: set E2E_RESET=true to run this")
    stack.make("reset")
    shop.outcomes.clear()  # those orders are gone


def test_reset_brings_the_first_day_back(first_day: None) -> None:
    products = shop.call("GET", "/api/products?size=100").body["content"]
    assert {p["sku"]: (p["name"], p["price"], p["stock"]) for p in products} == FIRST_DAY
    assert all(p["reserved"] == 0 for p in products)
    assert shop.count_orders() == 0
    assert shop.call("GET", "/api/payments").body["totalElements"] == 0


def test_two_of_500_keyboards_leave_498(first_day: None) -> None:
    assert shop.wait_for_outcome(shop.place_order(("SKU-1", 2)))["status"] == "CONFIRMED"
    shop.wait_until(lambda: shop.on_the_shelf("SKU-1") == (498, 0), 5, "498 keyboards, none held")


def test_a_hundred_customers_at_once_get_the_last_three_mats_and_no_more(first_day: None) -> None:
    def buy_one(customer: int) -> str:
        order = shop.order_for(("SKU-10", 1), customer=f"customer-{customer}")
        answer = shop.call("POST", "/api/orders", order, base=shop.ORDER_SERVICE)
        assert answer.status == 202, f"{answer.status} {answer.body}"
        return answer.body["orderId"]

    with ThreadPoolExecutor(100) as customers:
        order_ids = list(customers.map(buy_one, range(100)))
    shop.wait_until(lambda: shop.count_orders("PENDING") == 0, 40, "all 100 orders decided")

    orders = [shop.call("GET", f"/api/orders/{order_id}", base=shop.ORDER_SERVICE).body for order_id in order_ids]
    assert Counter((o["status"], o["cancelReason"]) for o in orders) == {
        ("CONFIRMED", None): 3,
        ("CANCELLED", "OUT_OF_STOCK"): 97,
    }
    shop.wait_until(lambda: shop.on_the_shelf("SKU-10") == (0, 0), 5, "no mat left and none held")
