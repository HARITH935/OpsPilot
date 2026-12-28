"""The Chaos API over HTTP (12.7, ADR 0040): what the gateway gets back."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fakes import FakeCluster, FakePrometheus
from fastapi.testclient import TestClient

from opspilot_chaos import scenario
from opspilot_chaos.api import create_app
from opspilot_chaos.live import LiveLab

SOMEBODY = {"X-OpsPilot-User": "github:a", "X-OpsPilot-Client-Ip": "10.0.0.1"}  # what the gateway adds


@pytest.fixture
def client() -> Iterator[TestClient]:
    # Runs never begin here (background does nothing): each answer is about the start alone
    lab = LiveLab(FakeCluster(), FakePrometheus(lambda: 0.0), scenario.load_all(), background=lambda work: None)
    with TestClient(create_app(lab)) as opened:
        yield opened


def test_anyone_may_look_and_the_answers_are_not_given_away(client: TestClient) -> None:
    seen = client.get("/api/chaos").json()
    assert seen["run"] is None
    assert {"id": "C05", "name": "Bad deploy"} in seen["scenarios"] and len(seen["scenarios"]) == 8
    assert "faulty_release" not in str(seen) and "ROLLBACK" not in str(seen)


def test_a_start_is_accepted_and_shown_to_everyone(client: TestClient) -> None:
    answer = client.post("/api/chaos/runs", json={"scenario": "c05"}, headers=SOMEBODY)
    assert answer.status_code == 202
    assert answer.json()["scenario"] == "C05" and answer.json()["state"] == "checking"
    assert client.get("/api/chaos").json()["run"] == answer.json()


def test_every_refusal_is_a_problem_the_page_can_show(client: TestClient) -> None:
    def post(which: str, headers: dict[str, str] = SOMEBODY) -> tuple[int, str, str | None]:
        answer = client.post("/api/chaos/runs", json={"scenario": which}, headers=headers)
        assert answer.headers["content-type"] == "application/problem+json"
        assert answer.json()["status"] == answer.status_code and answer.json()["detail"]
        return answer.status_code, answer.json()["title"], answer.headers.get("retry-after")

    assert post("C05", {})[0] == 401  # past the gateway: nobody to count it for
    assert post("C05", {"X-OpsPilot-User": "github:a"})[0] == 401
    assert post("C99")[0] == 404
    assert post("C09")[0] == 403
    assert client.post("/api/chaos/runs", json={"scenario": "C05"}, headers=SOMEBODY).status_code == 202
    assert post("C11", {**SOMEBODY, "X-OpsPilot-User": "github:b", "X-OpsPilot-Client-Ip": "10.0.0.2"})[0] == 409


def test_the_limit_says_when_to_come_back() -> None:
    lab = LiveLab(FakeCluster(), FakePrometheus(lambda: 9.0), scenario.load_all(), sleep=lambda s: None)
    lab.background = lambda work: work()  # over at once: the shop is not quiet (and `now` is the real clock)
    lab.now = iter(range(0, 10_000, 5)).__next__  # 5 s later at each look
    with TestClient(create_app(lab)) as client:
        assert client.post("/api/chaos/runs", json={"scenario": "C05"}, headers=SOMEBODY).status_code == 202
        again = client.post("/api/chaos/runs", json={"scenario": "C05"}, headers=SOMEBODY)
    assert again.status_code == 429 and 0 < int(again.headers["retry-after"]) < 600


def test_kubernetes_restarts_the_pod_when_the_look_for_leftovers_has_stopped() -> None:
    lab = LiveLab(FakeCluster(), FakePrometheus(lambda: 0.0), scenario.load_all())
    with TestClient(create_app(lab)) as client:
        assert client.get("/healthz/live").status_code == 200
        lab.close()
        assert client.get("/healthz/live").status_code == 503
