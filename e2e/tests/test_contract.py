"""What the shop's website may count on: the products in their order, a reason for every refused order, "not found" for
a number that doesn't exist, and on every answer which request it belongs to and which version gave it."""

import json
from datetime import datetime
from uuid import UUID, uuid4

import shop
from stack import Stack

TEN_PRODUCTS = [f"SKU-{number}" for number in range(1, 11)]

NOT_AN_ORDER = {
    "no items": shop.order_for(),
    "51 items": shop.order_for(*((f"SKU-{number}", 1) for number in range(51))),
    "quantity 0": shop.order_for(("SKU-1", 0)),
    "quantity 1001": shop.order_for(("SKU-1", 1001)),
    "one and a half": shop.order_for(("SKU-1", 1.5)),
    "the same product twice": shop.order_for(("SKU-1", 1), ("SKU-2", 1), ("SKU-1", 2)),
    "an address as customer id": shop.order_for(("SKU-1", 1), customer="somebody@example.com"),
    "no JSON": b"{not json",
    "more than 64 KB": shop.order_for(("SKU-1", 1), customer="c" * 70_000),
}


def test_the_ten_products_come_in_the_order_of_their_numbers(stack: Stack) -> None:
    everything = shop.call("GET", "/api/products?size=100").body
    assert [p["sku"] for p in everything["content"]] == TEN_PRODUCTS  # as text, SKU-10 would come second
    assert all(p["available"] == p["stock"] - p["reserved"] for p in everything["content"])

    second_page = shop.call("GET", "/api/products?page=1&size=4").body
    assert [p["sku"] for p in second_page["content"]] == TEN_PRODUCTS[4:8]
    assert second_page["totalElements"] == 10

    too_many = shop.call("GET", "/api/products?size=101")
    assert (too_many.status, too_many.code) == (400, "VALIDATION_ERROR")


def test_an_order_that_makes_no_sense_is_refused_and_not_stored(stack: Stack) -> None:
    orders_before = shop.count_orders()
    for what, body in NOT_AN_ORDER.items():
        answer = shop.call("POST", "/api/orders", body)
        assert (answer.status, answer.code) == (400, "VALIDATION_ERROR"), what
    assert shop.count_orders() == orders_before


def test_a_number_that_does_not_exist_is_not_found(stack: Stack) -> None:
    for path in (f"/api/orders/{uuid4()}", "/api/orders/abc", "/api/products/NOPE", "/internal/reserve"):
        answer = shop.call("GET", path)
        assert (answer.status, answer.code) == (404, "NOT_FOUND"), path


def test_an_order_is_taken_quickly_and_an_unknown_product_cancels_it(stack: Stack) -> None:
    answers = [shop.call("POST", "/api/orders", shop.order_for(("SKU-404", 1))) for _ in range(5)]
    assert [a.status for a in answers] == [202] * 5  # only the stock service knows the products, and it is asked later
    taken_in = sorted(a.seconds for a in answers)[2]  # the middle one: one slow answer may be the machine's fault
    shop.measured.append(f"An order is taken in {taken_in:.2f} s")
    assert taken_in < 0.5

    for answer in answers:
        order = shop.wait_for_outcome(answer.body["orderId"])
        assert (order["status"], order["cancelReason"]) == ("CANCELLED", "UNKNOWN_PRODUCT")


def test_the_order_list_has_one_status_newest_first_and_no_customer(stack: Stack) -> None:
    assert shop.wait_for_outcome(shop.place_order(("SKU-4", 1)))["status"] == "CONFIRMED"

    confirmed = shop.call("GET", "/api/orders?status=CONFIRMED&size=50").body["content"]
    assert {order["status"] for order in confirmed} == {"CONFIRMED"}
    created = [datetime.fromisoformat(order["createdAt"]) for order in confirmed]
    assert created == sorted(created, reverse=True)
    assert "customer" not in json.dumps(confirmed, default=str).lower()

    unknown = shop.call("GET", "/api/orders?status=SHIPPED")
    assert (unknown.status, unknown.code) == (400, "VALIDATION_ERROR")


def test_every_answer_names_its_request_and_its_version(stack: Stack) -> None:
    answers = {
        "/api/products?size=1": (200, "stock-1.0.0"),
        "/api/products/NOPE": (404, "stock-1.0.0"),
        "/api/orders?size=1": (200, "v1"),
        "/api/orders/abc": (404, "v1"),
        "/api/nothing": (404, "gateway-1.0.0"),  # no service was asked
        "/auth/me": (401, "gateway-1.0.0"),  # refused before any service
    }
    numbers = set()
    for path, (status, version) in answers.items():
        answer = shop.call("GET", path, headers={"X-Request-Id": "a number of my own"})
        assert answer.status == status, path
        assert answer.headers.get_all("X-Service-Version") == [version], path
        [number] = answer.headers.get_all("X-Request-Id")
        numbers.add(UUID(number))  # fails for the client's own text
        if status >= 400:
            assert answer.body["requestId"] == number, path
    assert len(numbers) == len(answers)  # each request has another one


def test_the_number_of_an_answer_finds_its_line_in_the_services_log(stack: Stack) -> None:
    answer = shop.call("POST", "/api/orders", shop.order_for(("SKU-404", 1)))

    number, order_id = answer.headers["X-Request-Id"], answer.body["orderId"]
    stack["order"].wait_for_log(rf"\[{number}\] .*Order {order_id} created")


def test_nothing_that_can_be_called_switches_the_release(stack: Stack) -> None:
    for base in (shop.GATEWAY, shop.ORDER_SERVICE):
        for path in ("/actuator/env", "/actuator/refresh", "/api/release", "/api/orders/release", "/release", "/admin"):
            answer = shop.call("POST", path, {"name": "RELEASE", "value": "v2-bad"}, base=base)
            assert answer.status in (404, 405), f"POST {base}{path} → {answer.status}"

    # What the service shows of itself: whether it is well, and its numbers. Nothing that changes anything
    about = shop.call("GET", "/actuator", base=shop.ORDER_SERVICE).body["_links"]
    assert set(about) <= {"self", "health", "health-path", "info", "prometheus"}
