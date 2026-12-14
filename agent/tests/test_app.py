"""The app over real HTTP (uvicorn on a free port, read with urllib), with in-memory parts and a fake Kafka."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
import uvicorn
from test_consumer import FakeConsumer, FakeMessage, make_handler, message, rewind_fake

from app.consumer import ConsumerLoop
from app.main import Parts, Settings, create_app, metrics_text
from app.store import MemoryStore


@dataclass
class Running:
    base: str
    parts: Parts


class SwitchableStore(MemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.reachable = True

    def ping(self) -> None:
        if not self.reachable:
            raise ConnectionError("connection refused")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def running() -> Iterator[Running]:
    store = SwitchableStore()
    handler = make_handler(store=store)
    consumer = FakeConsumer([FakeMessage(message("e1", "payment-service", ("error_share_5xx",)), 0)])
    parts = Parts(
        store=store, graph=handler.graph, handler=handler, loop=ConsumerLoop(consumer, handler, rewind=rewind_fake)
    )
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(Settings(), parts), port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    while handler.counters.alerts["new_incident"] == 0 and time.monotonic() < deadline:
        time.sleep(0.02)  # the loop has read the one message
    yield Running(f"http://127.0.0.1:{port}", parts)
    server.should_exit = True
    thread.join(timeout=10)


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_health(running: Running) -> None:
    assert get(f"{running.base}/healthz/live")[0] == 200
    assert get(f"{running.base}/healthz/ready")[0] == 200


def test_not_ready_while_the_database_is_away(running: Running) -> None:
    running.parts.store.reachable = False  # type: ignore[attr-defined]
    code, body = get(f"{running.base}/healthz/ready")
    assert code == 503
    assert "connection refused" in body
    assert get(f"{running.base}/healthz/live")[0] == 200  # alive: restarting wouldn't bring the database back


def test_an_incident_can_be_read_back(running: Running) -> None:
    code, body = get(f"{running.base}/api/incidents/det-e1")
    assert code == 200
    incident = json.loads(body)
    assert incident["incident_id"] == "det-e1"
    assert incident["severity"] == "SEV1"
    assert incident["affected_services"] == ["payment-service"]
    assert [e["step"] for e in incident["timeline"]] == ["triage"]
    assert get(f"{running.base}/api/incidents/no-such-thing")[0] == 404


def test_metrics_and_status(running: Running) -> None:
    code, body = get(f"{running.base}/metrics")
    assert code == 200
    assert 'agent_alerts_total{result="new_incident"} 1' in body
    assert "agent_steps_published_total 1" in body
    status = json.loads(get(f"{running.base}/status")[1])
    assert status["alerts"]["new_incident"] == 1


def test_metrics_text_is_prometheus_format() -> None:
    handler = make_handler()
    for line in metrics_text(handler.counters).splitlines():
        assert line.startswith("# HELP agent_") or line.startswith("# TYPE agent_") or line.startswith("agent_")
