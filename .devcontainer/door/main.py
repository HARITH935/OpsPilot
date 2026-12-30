"""The way into the lab from a Codespace (step 12.9, ADR 0047): passes every request on to the shop's front door,
logged in as the demo admin.

The Command Center knows one login, "Log in with GitHub", and that needs an OAuth app with this machine's own address.
But whoever opens this port has just logged in to GitHub: a Codespace's port is private, so it is the owner, alone on a
machine of their own. So nobody logs in twice. Each request gets the demo admin's token, in the cookie the gateway's own
login would have set, and the gateway checks it like any other one, its rule against forged writes included.

It listens on 127.0.0.1 only: GitHub's port forwarding, on the same machine, is the one way in.
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN_COOKIE = "opspilot_token"  # the gateway's login cookie (TokenCookie.java)
XSRF_COOKIE = "XSRF-TOKEN"  # the browser's half of the gateway's rule against forged writes (ADR 0022)
RENEW_AFTER = 20 * 60.0  # seconds: a token lasts 30 minutes
TIMEOUT = 30.0  # seconds for one answer
# What the page sends that the shop needs. Everything else stays outside, above all GitHub's own cookie for this port
PASSED_ON = ("Accept", "Accept-Encoding", "Content-Type", "If-Modified-Since", "If-None-Match", "X-XSRF-TOKEN")
# These describe one connection, not the answer (RFC 9110, 7.6.1). The length is counted again below
OF_THE_CONNECTION = {"connection", "content-length", "keep-alive", "transfer-encoding"}


class NoLogin(Exception):
    """The gateway didn't take the demo admin's password, or isn't up yet."""


class FrontDoor:
    """The shop's front door, and the demo admin's login there."""

    def __init__(self, host: str, port: int, password: str, now: Callable[[], float] = time.monotonic) -> None:
        self._host, self._port, self._password, self._now = host, port, password, now
        self._lock = threading.Lock()  # the browser asks for several things at once: one login for all of them
        self._token, self._since = "", 0.0

    def ask(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes | None = None
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        connection = http.client.HTTPConnection(self._host, self._port, timeout=TIMEOUT)
        try:
            connection.request(method, path, body=body, headers=dict(headers))
            answer = connection.getresponse()
            return answer.status, answer.getheaders(), answer.read()
        finally:
            connection.close()

    def token(self) -> str:
        with self._lock:
            if not self._token or self._now() - self._since > RENEW_AFTER:
                login = json.dumps({"username": "admin", "password": self._password}).encode()
                status, _, content = self.ask("POST", "/auth/token", {"Content-Type": "application/json"}, login)
                if status != 200:
                    raise NoLogin(f"the gateway answered {status} to the demo admin's login")
                self._token, self._since = str(json.loads(content)["access_token"]), self._now()
            return self._token

    def forget(self) -> None:
        """The gateway refused the token (a new cluster has new keys): the next request logs in again."""
        with self._lock:
            self._token = ""


def cookies(sent: str, token: str) -> str:
    """The admin's token, and of the browser's own cookies only the one that proves a write comes from this page."""
    proof = [part.strip() for part in sent.split(";") if part.strip().startswith(f"{XSRF_COOKIE}=")]
    return "; ".join([f"{TOKEN_COOKIE}={token}", *proof])


def door(front_door: FrontDoor) -> type[BaseHTTPRequestHandler]:
    class Door(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # keeps the connection open for the page's next request

        def pass_on(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {name: self.headers[name] for name in PASSED_ON if name in self.headers}
            headers["Host"] = "localhost"
            try:
                headers["Cookie"] = cookies(self.headers.get("Cookie", ""), front_door.token())
                status, answer, content = front_door.ask(self.command, self.path, headers, body)
            except (OSError, http.client.HTTPException, NoLogin) as e:
                print(f"{self.command} {self.path}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                text = f"The shop doesn't answer ({e}). Is .devcontainer/start.sh through?\n"
                status, answer, content = 502, [("Content-Type", "text/plain; charset=utf-8")], text.encode()
            if status == 401:
                front_door.forget()
            self.send_response_only(status)
            for name, value in answer:
                if name.lower() not in OF_THE_CONNECTION:
                    self.send_header(name, value)
            has_body = self.command != "HEAD" and status not in (204, 304)  # these three never have one
            if has_body:
                self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if has_body:
                self.wfile.write(content)

        do_GET = do_HEAD = do_POST = pass_on  # all the page uses

        def log_message(self, format: str, *args: object) -> None:
            return  # the front door writes a line for every request already

    return Door


def main() -> None:
    password = os.environ["DEMO_USERS_PASSWORD"]  # this Codespace's own random one, from deploy/docker/.env
    port = int(os.environ.get("PORT", "8000"))
    with ThreadingHTTPServer(("127.0.0.1", port), door(FrontDoor("127.0.0.1", 80, password))) as server:
        print(f"the Command Center, logged in as the demo admin: http://localhost:{port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
