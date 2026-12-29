"""The door in front of a stand-in for the shop: a real little web server that writes down what it was asked."""

import http.client
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from main import RENEW_AFTER, FrontDoor, door


class Shop:
    """Answers logins with token-1, token-2, ... and everything else with `answer`."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, dict[str, str], bytes]] = []
        self.logins = 0
        self.login_status = 200
        self.answer: tuple[int, list[tuple[str, str]], bytes] = (200, [("Content-Type", "application/json")], b"{}")
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.do_GET()

            do_HEAD = do_POST

            def do_GET(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/auth/token":
                    assert json.loads(body) == {"username": "admin", "password": "a-long-password"}
                    shop.logins += 1
                    answer = json.dumps({"access_token": f"token-{shop.logins}"}).encode()
                    status, headers = shop.login_status, [("Content-Type", "application/json")]
                else:
                    shop.asked.append((self.command, self.path, dict(self.headers.items()), body))
                    status, headers, answer = shop.answer
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(answer)

            def log_message(self, format: str, *args: object) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def shop() -> Iterator[Shop]:
    shop = Shop()
    threading.Thread(target=shop.server.serve_forever, daemon=True).start()
    yield shop
    shop.server.shutdown()
    shop.server.server_close()


@pytest.fixture
def browser(shop: Shop, clock: Clock) -> Iterator[http.client.HTTPConnection]:
    front_door = FrontDoor("127.0.0.1", shop.server.server_port, "a-long-password", clock)
    server = ThreadingHTTPServer(("127.0.0.1", 0), door(front_door))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    yield connection
    connection.close()
    server.shutdown()
    server.server_close()


def ask(browser: http.client.HTTPConnection, method: str, path: str, **headers: str) -> tuple[int, bytes]:
    browser.request(method, path, headers={name.replace("_", "-"): value for name, value in headers.items()})
    answer = browser.getresponse()
    return answer.status, answer.read()


def test_every_request_is_the_admins_and_githubs_own_things_stay_outside(
    browser: http.client.HTTPConnection, shop: Shop
) -> None:
    githubs = {"Cookie": "tunnel=githubs-key; XSRF-TOKEN=abc", "Origin": "https://x-8000.app.github.dev"}
    status, _ = ask(browser, "GET", "/api/chaos?a=1", Accept="application/json", X_Forwarded_Host="x", **githubs)
    assert status == 200
    method, path, headers, _ = shop.asked[0]
    assert (method, path) == ("GET", "/api/chaos?a=1")
    assert headers["Cookie"] == "opspilot_token=token-1; XSRF-TOKEN=abc"
    assert headers["Host"] == "localhost"
    assert headers["Accept"] == "application/json"
    assert "Origin" not in headers and "X-Forwarded-Host" not in headers


def test_a_write_brings_its_body_and_the_proof_that_this_page_sent_it(
    browser: http.client.HTTPConnection, shop: Shop
) -> None:
    shop.answer = (202, [("Content-Type", "application/json")], b'{"id":"c01-1"}')
    body = b'{"scenario":"C01"}'
    headers = {"Content-Type": "application/json", "X-XSRF-TOKEN": "abc", "Cookie": "XSRF-TOKEN=abc"}
    browser.request("POST", "/api/chaos/runs", body=body, headers=headers)
    answer = browser.getresponse()
    assert (answer.status, answer.read()) == (202, b'{"id":"c01-1"}')
    _, _, sent, sent_body = shop.asked[0]
    assert sent_body == body
    assert (sent["X-XSRF-TOKEN"], sent["Content-Type"]) == ("abc", "application/json")


def test_one_login_for_many_requests_renewed_before_it_runs_out(
    browser: http.client.HTTPConnection, shop: Shop, clock: Clock
) -> None:
    ask(browser, "GET", "/1")
    ask(browser, "GET", "/2")
    clock.now += RENEW_AFTER + 1
    ask(browser, "GET", "/3")
    assert [headers["Cookie"] for _, _, headers, _ in shop.asked] == [
        "opspilot_token=token-1",
        "opspilot_token=token-1",
        "opspilot_token=token-2",
    ]


def test_a_refused_token_is_not_used_again(browser: http.client.HTTPConnection, shop: Shop) -> None:
    shop.answer = (401, [], b"")
    assert ask(browser, "GET", "/auth/me")[0] == 401
    shop.answer = (200, [], b"{}")
    ask(browser, "GET", "/auth/me")
    assert shop.asked[1][2]["Cookie"] == "opspilot_token=token-2"


def test_the_answer_comes_back_whole(browser: http.client.HTTPConnection, shop: Shop) -> None:
    shop.answer = (200, [("Set-Cookie", "XSRF-TOKEN=new; Path=/"), ("Set-Cookie", "b=2"), ("ETag", '"1"')], b"page")
    browser.request("GET", "/")
    answer = browser.getresponse()
    assert answer.read() == b"page"
    assert answer.headers.get_all("Set-Cookie") == ["XSRF-TOKEN=new; Path=/", "b=2"]
    assert answer.headers.get_all("Content-Length") == ["4"]
    assert answer.headers.get_all("Date") is not None and len(answer.headers.get_all("Date") or []) == 1


@pytest.mark.parametrize(("method", "status"), [("GET", 304), ("HEAD", 200)])
def test_an_answer_without_a_body_does_not_block_the_next_one(
    browser: http.client.HTTPConnection, shop: Shop, method: str, status: int
) -> None:
    shop.answer = (status, [("ETag", '"1"')], b"")
    assert ask(browser, method, "/", If_None_Match='"1"') == (status, b"")
    assert shop.asked[0][2]["If-None-Match"] == '"1"'
    shop.answer = (200, [], b"next")
    assert ask(browser, "GET", "/next") == (200, b"next")  # on the same connection


def test_says_so_while_the_shop_is_not_there_yet(browser: http.client.HTTPConnection, shop: Shop) -> None:
    shop.login_status = 503
    status, text = ask(browser, "GET", "/")
    assert status == 502
    assert b"start.sh" in text
    assert shop.asked == []  # nobody gets through without the login
    shop.login_status = 200
    assert ask(browser, "GET", "/")[0] == 200
