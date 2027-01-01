"""order-service goes away in the middle of its work: told to stop (every new release does that) or killed."""

import json
import re
import socket
import subprocess
import time

import shop
from stack import Stack


class HalfAnOrder:
    """A POST /api/orders whose second half is still on its way: a request the service has begun and can't finish."""

    def __init__(self, port: int) -> None:
        body = json.dumps(shop.order_for(("SKU-6", 1))).encode()
        head = (
            "POST /api/orders HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        )
        self.second_half = body[len(body) // 2 :]
        self.connection = socket.create_connection(("localhost", port), timeout=15)
        self.connection.sendall(head.encode() + body[: len(body) // 2])

    def finish(self) -> str:
        """Sends the rest and returns the whole answer, headers and body."""
        with self.connection:
            self.connection.sendall(self.second_half)
            answer = b""
            while part := self.connection.recv(4096):
                answer += part
        return answer.decode()


def check_it_ended(order_id: str) -> None:
    """Confirmed. Or, if this machine took longer than the saga's 30 s to start the service again, cancelled for
    exactly that reason. Never stuck."""
    order = shop.wait_for_outcome(order_id)
    assert order["status"] == "CONFIRMED" or order["cancelReason"] == "TIMEOUT"


def test_told_to_stop_it_finishes_the_running_request_first(stack: Stack) -> None:
    service = stack["order"]
    on_its_way = shop.place_order(("SKU-5", 1))  # taken, and nothing more yet
    half_an_order = HalfAnOrder(service.port)
    time.sleep(0.5)  # the service is now reading it
    try:
        told = time.monotonic()
        stopping = subprocess.Popen(["docker", "stop", service.container], stdout=subprocess.DEVNULL)
        service.wait_for_log("Commencing graceful shutdown")
        answer = half_an_order.finish()
        assert stopping.wait(timeout=15) == 0
        assert answer.startswith("HTTP/1.1 202")
        assert time.monotonic() - told < 10
        assert service.exit_code() == 143  # it ended by itself; 137 would mean Docker had to kill it
    finally:
        stack.start("order")

    check_it_ended(on_its_way)
    check_it_ended(re.search(r'"orderId":"([^"]+)"', answer).group(1))


def test_killed_it_loses_no_order(stack: Stack) -> None:
    order_id = shop.place_order(("SKU-5", 1))
    subprocess.run(["docker", "kill", stack["order"].container], check=True, stdout=subprocess.DEVNULL)
    try:
        assert stack["order"].exit_code() == 137
    finally:
        stack.start("order")

    check_it_ended(order_id)
