"""GrafanaAnnotations against a tiny stand-in for Grafana's HTTP API: what it sends, and that it logs in."""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from opspilot_chaos.grafana import GrafanaAnnotations

seen: list[tuple[str, str, str | None, dict[str, object]]] = []  # method, path, Authorization header, body


class StandIn(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append((self.command, self.path, self.headers.get("Authorization"), body))
        reply = json.dumps({"id": 42, "message": "Annotation added"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    do_POST = _answer
    do_PATCH = _answer

    def log_message(self, *_args: object) -> None:  # quiet test output
        pass


@pytest.fixture
def grafana() -> Iterator[str]:
    seen.clear()
    server = HTTPServer(("127.0.0.1", 0), StandIn)  # port 0: any free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


def test_a_fault_becomes_one_annotation_with_a_start_and_an_end(grafana: str) -> None:
    annotations = GrafanaAnnotations(grafana, "admin", "s3cret")

    mark = annotations.start("C12 Payment provider failures", ["chaos", "C12"])
    annotations.end(mark)

    (post, patch) = seen
    assert mark == 42
    assert post[:2] == ("POST", "/api/annotations")
    assert post[3]["tags"] == ["chaos", "C12"] and post[3]["text"] == "C12 Payment provider failures"
    assert patch[:2] == ("PATCH", "/api/annotations/42")
    assert set(patch[3]) == {"timeEnd"}  # only the end changes; start, text and tags stay
    assert patch[3]["timeEnd"] >= post[3]["time"]  # type: ignore[operator]  (milliseconds)
    assert post[3]["time"] > 1_700_000_000_000  # type: ignore[operator]  (milliseconds, not seconds)


def test_it_logs_in_as_the_given_user(grafana: str) -> None:
    GrafanaAnnotations(grafana, "admin", "s3cret").start("x", ["chaos"])

    assert seen[0][2] == "Basic " + base64.b64encode(b"admin:s3cret").decode()
