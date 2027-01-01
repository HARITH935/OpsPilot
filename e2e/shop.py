"""The shop as a client sees it: HTTP through the gateway on :8080. Plus three looks behind the scenes that a test
needs: order-service itself on :18081 (for more requests than the gateway lets one caller send), a service's Prometheus
metrics, and the messages on a Kafka topic (with Kafka's own tools in its container)."""

import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from email.message import Message as Headers
from typing import Any

GATEWAY = "http://localhost:8080"
ORDER_SERVICE = "http://localhost:18081"  # no rate limit and no circuit breaker in between
KAFKA_CONTAINER = "opspilot-kafka"
KAFKA_BIN = "/opt/kafka/bin"
POLL = 0.3  # seconds between two looks
DECIDED = ("CONFIRMED", "CANCELLED")
outcomes: dict[str, dict] = {}  # every order whose end a test of this run has seen, as it was then
measured: list[str] = []  # the numbers behind this run's "passed"; printed at the end (conftest.py)


@dataclass
class Answer:
    status: int
    headers: Headers  # names in any spelling; get_all(name) shows a header that was sent twice
    body: Any  # the JSON body, or None
    seconds: float

    @property
    def detail(self) -> str:
        return self.body.get("detail", "") if isinstance(self.body, dict) else ""

    @property
    def code(self) -> str:  # the fixed word for programs in every error, e.g. VALIDATION_ERROR
        return self.body.get("code", "") if isinstance(self.body, dict) else ""


# When the last 9 requests of each route went to the gateway, e.g. of "/api/orders"
sent: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=9))


def take_turns(path: str) -> None:
    """Waits if the route already got 9 requests within the last second. The gateway lets a caller without a token
    send 10 and answers the next one with 429: that is test_rate_limit's business, not a surprise in any other test."""
    earlier = sent["/".join(path.partition("?")[0].split("/")[:3])]
    if len(earlier) == earlier.maxlen:
        time.sleep(max(0.0, earlier[0] + 1.05 - time.monotonic()))
    earlier.append(time.monotonic())


def call(
    method: str,
    path: str,
    body: Any = None,
    base: str = GATEWAY,
    headers: dict[str, str] | None = None,
    hurry: bool = False,  # don't keep to the gateway's limit
) -> Answer:
    """Any status comes back as an Answer (no exception for 4xx / 5xx): the tests check statuses themselves.
    A body of bytes is sent as it is, anything else as JSON."""
    if base == GATEWAY and not hurry:
        take_turns(path)
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        base + path, method=method, data=data, headers={"Content-Type": "application/json"} | (headers or {})
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            status, answered, raw = response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        status, answered, raw = error.code, error.headers, error.read()
    seconds = time.perf_counter() - start
    # Decimals, not floats: 89.99 * 2 must be exactly 179.98
    parsed = json.loads(raw, parse_float=Decimal) if raw.strip().startswith((b"{", b"[")) else None
    return Answer(status, answered, parsed, seconds)


def wait_until(check: Callable[[], Any], timeout: float, what: str) -> Any:
    """Calls check() until it returns something truthy, and returns that; fails after `timeout` seconds."""
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result:
            return result
        if time.monotonic() > deadline:
            raise AssertionError(f"Not within {timeout} s: {what}")
        time.sleep(POLL)


# ── The shop ────────────────────────────────────────────────────────────────────────────────────────────────────────


def order_for(*items: tuple[str, int], customer: str = "e2e") -> dict:
    """The body of a POST /api/orders."""
    return {"customerId": customer, "items": [{"sku": sku, "qty": qty} for sku, qty in items]}


def place_order(*items: tuple[str, int]) -> str:
    answer = call("POST", "/api/orders", order_for(*items))
    assert answer.status == 202, f"POST /api/orders → {answer.status} {answer.body}"
    return answer.body["orderId"]


def count_orders(status: str = "") -> int:
    """How many orders there are, or how many with this status."""
    answer = call("GET", "/api/orders?size=1" + (f"&status={status}" if status else ""), base=ORDER_SERVICE)
    assert answer.status == 200, f"GET /api/orders → {answer.status}"
    return answer.body["totalElements"]


def order(order_id: str) -> dict:
    answer = call("GET", f"/api/orders/{order_id}")
    assert answer.status == 200, f"GET /api/orders/{order_id} → {answer.status}"
    return answer.body


def wait_for_outcome(order_id: str, timeout: float = 40) -> dict:
    """The order once the saga has decided: CONFIRMED or CANCELLED (the saga timeout is 30 s, so 40 s is enough)."""
    outcomes[order_id] = wait_until(
        lambda: (o := order(order_id))["status"] in DECIDED and o,
        timeout,
        f"order {order_id} CONFIRMED or CANCELLED",
    )
    return outcomes[order_id]


def product(sku: str) -> dict:
    answer = call("GET", f"/api/products/{sku}")
    assert answer.status == 200, f"GET /api/products/{sku} → {answer.status}"
    return answer.body


def on_the_shelf(sku: str) -> tuple[int, int]:
    """(stock, reserved) from the product list. It always comes from the database: what it says is true right now."""
    [found] = [p for p in call("GET", "/api/products?size=100").body["content"] if p["sku"] == sku]
    return found["stock"], found["reserved"]


# Stock is read through inventory's product cache (step 2.10). A read that races a stock change can keep an old copy for
# up to the 60 s TTL (the known cache-aside limit), so waits for a stock value allow that long. Normally it's < 1 s.
STOCK_SETTLES = 65


def stock(sku: str) -> tuple[int, int]:
    """(stock, reserved) of a product."""
    found = product(sku)
    return found["stock"], found["reserved"]


def wait_for_stock(sku: str, expected: tuple[int, int]) -> None:
    wait_until(lambda: stock(sku) == expected, STOCK_SETTLES, f"{sku} at (stock, reserved) = {expected}")


def payments_for(order_id: str) -> list[dict]:
    answer = call("GET", "/api/payments?size=100")  # newest first: an order of this test is among them
    assert answer.status == 200, f"GET /api/payments → {answer.status}"
    return [p for p in answer.body["content"] if p["orderId"] == order_id]


# ── Behind the scenes ───────────────────────────────────────────────────────────────────────────────────────────────


def metrics_page(base: str) -> str:
    """All of a service's numbers, one per line, as Prometheus reads them."""
    with urllib.request.urlopen(base + "/actuator/prometheus", timeout=10) as response:
        return response.read().decode()


def metric(name_and_labels: str, base: str = GATEWAY) -> float:
    """A value from /actuator/prometheus, e.g. 'gateway_ratelimit_rejected_total{key_type="ip",route="products"}';
    0 if it isn't there (yet)."""
    match = re.search("^" + re.escape(name_and_labels) + r" (\S+)$", metrics_page(base), re.MULTILINE)
    return float(match.group(1)) if match else 0.0


@dataclass
class Message:
    key: str
    value: str  # the event envelope, as JSON text


def kafka_messages(topic: str) -> list[Message]:
    """Every message on the topic, read from the beginning (Kafka's console consumer, inside its container)."""
    result = subprocess.run(
        [
            "docker",
            "exec",
            KAFKA_CONTAINER,
            f"{KAFKA_BIN}/kafka-console-consumer.sh",
            "--bootstrap-server",
            "localhost:9092",
            "--topic",
            topic,
            "--from-beginning",
            "--timeout-ms",
            "8000",
            "--formatter-property",
            "print.key=true",
            "--formatter-property",
            "key.separator=\t",
        ],
        capture_output=True,
        text=True,
    )
    messages = []
    for line in result.stdout.splitlines():
        if "\t" in line:
            key, value = line.split("\t", 1)
            messages.append(Message(key, value))
    return messages


def kafka_send(topic: str, message: Message) -> None:
    """Sends a message again exactly as it was: the same key, the same bytes (so the same eventId)."""
    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            KAFKA_CONTAINER,
            f"{KAFKA_BIN}/kafka-console-producer.sh",
            "--bootstrap-server",
            "localhost:9092",
            "--topic",
            topic,
            "--reader-property",
            "parse.key=true",
            "--reader-property",
            "key.separator=\t",
        ],
        input=f"{message.key}\t{message.value}\n",
        text=True,
        check=True,
        capture_output=True,
    )
