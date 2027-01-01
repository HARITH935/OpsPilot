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


def check_it_was_finished(order_id: str) -> None:
    """Confirmed: back again, the service went on with its work. Cancelled after 30 s is for one that stays away."""
    order = shop.wait_for_outcome(order_id)
    assert (order["status"], order["cancelReason"]) == ("CONFIRMED", None)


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
        seconds = time.monotonic() - told
        shop.measured.append(f"Told to stop, order-service finished its request and was gone after {seconds:.1f} s")
        assert answer.startswith("HTTP/1.1 202")
        assert seconds < 10
        assert service.exit_code() == 143  # it ended by itself; 137 would mean Docker had to kill it
    finally:
        stack.start("order")

    check_it_was_finished(on_its_way)
    check_it_was_finished(re.search(r'"orderId":"([^"]+)"', answer).group(1))


def test_killed_in_the_middle_of_an_order_it_still_finishes_it(stack: Stack) -> None:
    order_id = shop.place_order(("SKU-5", 1))
    killed = time.monotonic()
    subprocess.run(["docker", "kill", stack["order"].container], check=True, stdout=subprocess.DEVNULL)
    try:
        assert stack["order"].exit_code() == 137
    finally:
        stack.start("order")
    back = time.monotonic() - killed  # it runs, and Kafka has given it the dead one's partitions

    check_it_was_finished(order_id)
    shop.measured.append(
        f"Killed, order-service was back at work after {back:.0f} s and finished its order "
        f"{time.monotonic() - killed:.0f} s after the kill"
    )
