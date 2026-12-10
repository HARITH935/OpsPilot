"""The logged-in shoppers renew their logins before the gateway's 30-minute tokens run out.

Found by the second normal-traffic proof run (PR #93): exactly 30 min after the one login at the start, half of all
requests got 401 and the shop's traffic fell by two thirds. Every run before was shorter than 30 min.
"""

import importlib
import json
import sys
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import ModuleType
from typing import Any

import pytest
from locust.env import Environment
from locust.exception import StopTest

MIN = 60.0


def load(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("DEMO_USERS_PASSWORD", "test-password")
    sys.modules.pop("locustfile", None)  # a fresh copy: its tokens and its clock are module state
    return importlib.import_module("locustfile")


class FakeLogins:
    """Stands in for fetch_tokens: a new set of three tokens per call ("viewer-2" = viewer's second), or a failure."""

    def __init__(self, module: ModuleType) -> None:
        self.module = module
        self.calls = 0
        self.fail = False
        self.during: Callable[[], None] | None = None  # runs while the login "waits for the network"

    def __call__(self, environment: Environment) -> list[str]:
        self.calls += 1
        if self.during:
            self.during()
        if self.fail:
            raise self.module.LoginError("Login as viewer: expected 200, got 503")
        return [f"{user}-{self.calls}" for user in ("viewer", "engineer", "admin")]


class Shop:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.module = load(monkeypatch)
        self.now = 0.0
        self.logins = FakeLogins(self.module)
        monkeypatch.setattr(self.module, "clock", lambda: self.now)
        monkeypatch.setattr(self.module, "fetch_tokens", self.logins)
        self.env = Environment(user_classes=[self.module.LoggedInShopper], host="http://shop.test")

    def token(self, login: int, at_minute: float) -> str:
        self.now = at_minute * MIN
        return self.module.current_token(self.env, login)


@pytest.fixture
def shop(monkeypatch: pytest.MonkeyPatch) -> Shop:
    shop = Shop(monkeypatch)
    shop.module.log_in(shop.env)  # the login when the test starts
    return shop


def test_the_start_gives_each_demo_user_a_token(shop: Shop) -> None:
    assert shop.module.tokens == ["viewer-1", "engineer-1", "admin-1"]
    assert shop.env.process_exit_code is None


def test_a_token_younger_than_20_minutes_is_used_as_it_is(shop: Shop) -> None:
    assert shop.token(1, at_minute=19.99) == "engineer-1"
    assert shop.logins.calls == 1


def test_all_three_are_renewed_every_20_minutes(shop: Shop) -> None:
    assert shop.token(2, at_minute=20) == "admin-2"
    assert shop.token(0, at_minute=39.99) == "viewer-2"
    assert shop.token(0, at_minute=40) == "viewer-3"  # 20 min after the renewal, not after the start
    assert shop.logins.calls == 3


def test_while_one_shopper_renews_the_others_keep_the_old_token(shop: Shop) -> None:
    seen: list[str] = []
    # another shopper's request while the renewal waits for the network: no second renewal, the old token
    shop.logins.during = lambda: seen.append(shop.module.current_token(shop.env, 1))
    assert shop.token(0, at_minute=20) == "viewer-2"
    assert seen == ["engineer-1"]
    assert shop.logins.calls == 2
    assert shop.module.renewing is False  # ready for the next one


def test_a_failed_renewal_keeps_the_old_tokens_and_tries_again_a_minute_later(shop: Shop) -> None:
    shop.logins.fail = True
    assert shop.token(0, at_minute=20) == "viewer-1"  # still valid for 10 min
    assert shop.token(0, at_minute=20.99) == "viewer-1"
    assert shop.logins.calls == 2  # no new try within the minute: login allows only 10 a minute

    shop.logins.fail = False
    assert shop.token(0, at_minute=21) == "viewer-3"
    assert shop.token(0, at_minute=40.99) == "viewer-3"
    assert shop.token(0, at_minute=41) == "viewer-4"


def test_a_failed_login_at_the_start_still_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    shop = Shop(monkeypatch)
    shop.logins.fail = True
    shop.module.log_in(shop.env)
    assert shop.module.tokens == []
    assert shop.env.process_exit_code == 1
    with pytest.raises(StopTest):
        shop.module.LoggedInShopper(shop.env)


def test_each_request_carries_its_users_current_token(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    def record(self: Any, method: str, path: str, expected: int, name: str | None = None, **kwargs: Any) -> None:
        sent.append(self.client.headers["Authorization"])  # what this request would send

    monkeypatch.setattr(shop.module.Shopper, "call", record)
    shopper = shop.module.LoggedInShopper(shop.env)  # the first shopper is the first demo user
    shopper.browse_catalogue()
    shop.now = 20 * MIN
    shopper.view_product()
    assert sent == ["Bearer viewer-1", "Bearer viewer-2"]


# ── fetch_tokens against a stand-in for the gateway's /auth/token ──────────────────────────────────────────────


@pytest.fixture
def gateway() -> Iterator[dict[str, Any]]:
    """A local web server answering POST /auth/token with whatever the test puts in `answer`."""
    state: dict[str, Any] = {"answer": (200, {"access_token": "token"}), "users": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 (the name http.server calls)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["users"].append(body["username"])
            status, payload = state["answer"]
            data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: Any) -> None:  # quiet
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def test_fetch_tokens_logs_in_as_each_demo_user(monkeypatch: pytest.MonkeyPatch, gateway: dict[str, Any]) -> None:
    module = load(monkeypatch)
    tokens = module.fetch_tokens(Environment(host=gateway["url"]))
    assert tokens == ["token", "token", "token"]
    assert gateway["users"] == ["viewer", "engineer", "admin"]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ((401, {"title": "Unauthorized"}), "Login as viewer: "),
        ((200, b"not json"), "no access_token"),
        ((200, {"token": "elsewhere"}), "no access_token"),
    ],
)
def test_fetch_tokens_turns_a_bad_answer_into_a_login_error(
    monkeypatch: pytest.MonkeyPatch, gateway: dict[str, Any], answer: tuple[int, Any], message: str
) -> None:
    module = load(monkeypatch)
    gateway["answer"] = answer
    with pytest.raises(module.LoginError, match=message):
        module.fetch_tokens(Environment(host=gateway["url"]))
    assert gateway["users"] == ["viewer"]  # stopped at the first


def test_fetch_tokens_needs_the_password(monkeypatch: pytest.MonkeyPatch) -> None:
    module = load(monkeypatch)
    monkeypatch.delenv("DEMO_USERS_PASSWORD")
    with pytest.raises(module.LoginError, match="DEMO_USERS_PASSWORD"):
        module.fetch_tokens(Environment(host="http://unused.test"))
