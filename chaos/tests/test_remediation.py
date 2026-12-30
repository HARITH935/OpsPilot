"""Phase 10's acceptance (10.6): the stand-in for the admin answers the right plan only, once, and the runner keeps the
fault in until the agent's verdict. Then its HTTP client against a tiny stand-in for the gateway."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from opspilot_chaos.remediation import Refused, Remediation, ShopIncidents, StandIn
from opspilot_chaos.runner import SAMPLE, Runner
from opspilot_chaos.scenario import Scenario
from tests.fakes import FakeClock, FakeCluster, FakePrometheus, FakeTraffic
from tests.test_runner import scenario

INJECTED = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
TRUTH = {"root_service": "payment-service", "category": "config_error", "remediation": ["ROLLBACK_DEPLOYMENT"]}
C01 = scenario(id="C01", ground_truth=TRUTH)


def incident(iid: str, action: str = "ROLLBACK_DEPLOYMENT", target: str = "payment-service", **extra: Any) -> dict:
    """An incident as GET /api/incidents/{id} answers, with the fields the stand-in reads."""
    return {
        "incident_id": iid,
        "alerts": [{"occurred_at": (INJECTED + timedelta(minutes=2)).isoformat()}],
        "status": "diagnosed",
        "plan": {"action": action, "target": target, "params": {}},
        "plan_id": hashlib.sha256(f"{action} {target}".encode()).hexdigest()[:12],
        "approval": "pending",
        "recovered": None,
        "timeline": [],
    } | extra


class FakeIncidents:
    def __init__(self, *incidents: dict) -> None:
        self.incidents = {i["incident_id"]: i for i in incidents}
        self.answers: list[tuple[str, str, str]] = []
        self.refuse_next = 0  # answers to turn down with a 409 first (the incident is busy)

    def all(self) -> list[dict]:
        return list(self.incidents.values())

    def answer(self, incident_id: str, decision: str, plan_id: str) -> None:
        if self.refuse_next:
            self.refuse_next -= 1
            raise Refused(409, "the incident is being investigated; try again in a moment")
        self.answers.append((incident_id, decision, plan_id))
        self.incidents[incident_id]["approval"] = "approved" if decision == "approve" else "rejected"


def stand_in(incidents: FakeIncidents, sc: Scenario = C01, minutes: float = 5) -> StandIn:
    return StandIn(incidents, sc, INJECTED, log=lambda _: None, clock=lambda: INJECTED + timedelta(minutes=minutes))


def test_the_right_plan_is_approved_and_the_fault_stays_until_the_verdict() -> None:
    agent = FakeIncidents(incident("inc-1"))
    s = stand_in(agent)
    assert s.check() is False  # approved now; no verdict yet
    pid = agent.incidents["inc-1"]["plan_id"]
    assert agent.answers == [("inc-1", "approve", pid)]
    assert (s.record.incident_id, s.record.plan, s.record.seconds_to_approval) == (
        "inc-1",
        "ROLLBACK_DEPLOYMENT payment-service",
        300.0,
    )
    assert s.check() is False and len(agent.answers) == 1  # answered once, never twice
    agent.incidents["inc-1"] |= {
        "status": "resolved",
        "recovered": True,
        "timeline": [
            {"step": "execute", "summary": "ROLLBACK_DEPLOYMENT payment-service: rolled payment-service back"},
            {"step": "verify_recovery", "summary": "recovered: healthy for 3 min: SLOs met by payment-service"},
            {"step": "postmortem", "summary": "postmortem written (40 lines)"},
        ],
    }
    assert s.check() is True
    assert s.record == Remediation(
        incident_id="inc-1",
        plan="ROLLBACK_DEPLOYMENT payment-service",
        seconds_to_approval=300.0,
        status="resolved",
        recovered=True,
        verdict="recovered: healthy for 3 min: SLOs met by payment-service",
        seconds_to_verdict=300.0,
    )


@pytest.mark.parametrize(
    ("action", "target"),
    [("RESTART_POD", "payment-service"), ("ROLLBACK_DEPLOYMENT", "order-service")],  # wrong action, wrong service
)
def test_a_plan_that_isnt_the_scenarios_remediation_is_rejected(action: str, target: str) -> None:
    agent = FakeIncidents(incident("inc-1", action, target))
    s = stand_in(agent)
    assert s.check() is False
    assert [a[1] for a in agent.answers] == ["reject"]
    assert s.record.incident_id is None and s.record.rejected == [f"inc-1: {action} {target}"]


def test_one_plan_per_fault_a_second_right_one_is_rejected() -> None:
    """A second rollback would put back the revision the first one replaced."""
    agent = FakeIncidents(incident("inc-1"), incident("inc-2"))
    s = stand_in(agent)
    s.check()
    assert [(a[0], a[1]) for a in agent.answers] == [("inc-1", "approve"), ("inc-2", "reject")]
    assert s.record.incident_id == "inc-1" and s.record.rejected == ["inc-2: ROLLBACK_DEPLOYMENT payment-service"]


def test_an_incident_from_before_the_fault_is_left_alone() -> None:
    early = incident("inc-0", alerts=[{"occurred_at": (INJECTED - timedelta(minutes=3)).isoformat()}])
    agent = FakeIncidents(early)
    assert stand_in(agent).check() is False and agent.answers == []


def test_an_early_incident_the_agent_looked_at_during_the_fault_is_answered() -> None:
    """C08 on 2026-12-29: the alarm came before the fault, the look after it, and the right plan was never answered."""
    alarm = [{"occurred_at": (INJECTED - timedelta(seconds=80)).isoformat()}]
    agent = FakeIncidents(
        incident("before", alerts=alarm, look_at=(INJECTED - timedelta(seconds=1)).isoformat()),
        incident("during", alerts=alarm, look_at=(INJECTED + timedelta(seconds=85)).isoformat()),
        incident("not-yet", alerts=alarm, look_at=None),
    )
    s = stand_in(agent)
    s.check()
    assert [(a[0], a[1]) for a in agent.answers] == [("during", "approve")] and s.record.incident_id == "during"


def test_a_wrong_plan_of_such_an_incident_is_rejected_like_any_other() -> None:
    alarm = [{"occurred_at": (INJECTED - timedelta(seconds=80)).isoformat()}]
    wrong = {"action": "SCALE_DEPLOYMENT", "target": "order-service", "params": {}}
    agent = FakeIncidents(
        incident("during", alerts=alarm, look_at=(INJECTED + timedelta(seconds=85)).isoformat(), plan=wrong)
    )
    s = stand_in(agent)
    s.check()
    assert [(a[0], a[1]) for a in agent.answers] == [("during", "reject")] and s.record.incident_id is None


def test_an_answer_the_agent_cant_take_yet_is_given_again_next_round() -> None:
    agent = FakeIncidents(incident("inc-1"))
    agent.refuse_next = 1
    s = stand_in(agent)
    s.check()
    assert agent.answers == [] and s.record.incident_id is None
    s.check()
    assert [a[1] for a in agent.answers] == ["approve"] and s.record.incident_id == "inc-1"


def test_a_plan_that_wasnt_carried_out_is_a_verdict_too() -> None:
    agent = FakeIncidents(incident("inc-1"))
    s = stand_in(agent)
    s.check()
    not_done = "not carried out: the executor refused (409): no earlier revision; a human takes over"
    agent.incidents["inc-1"] |= {
        "status": "escalated",
        "recovered": False,
        "timeline": [{"step": "execute", "summary": not_done}],
    }
    assert s.check() is True
    assert (s.record.status, s.record.recovered, s.record.verdict) == ("escalated", False, not_done)


def test_a_fix_pull_request_is_recorded_with_its_link() -> None:
    agent = FakeIncidents(incident("inc-1", action="CODE_FIX_PR", target="inventory-service"))
    truth = {"root_service": "inventory-service", "category": "code_bug", "remediation": ["RESTART_POD", "CODE_FIX_PR"]}
    s = stand_in(agent, scenario(id="C02", ground_truth=truth), minutes=20)
    s.check()
    assert [a[1] for a in agent.answers] == ["approve"]
    opened = "the fix passed its tests: pull request https://github.com/o/r/pull/7 for a human to review. Tests run: 41"
    agent.incidents["inc-1"] |= {
        "status": "escalated",
        "recovered": False,
        "pull_request": "https://github.com/o/r/pull/7",
        "timeline": [
            {"step": "execute", "summary": "fix 0123456789ab (attempt 1 of 2)"},
            {"step": "verify_fix", "summary": opened},
        ],
    }
    assert s.check() is True
    assert (s.record.pull_request, s.record.verdict, s.record.seconds_to_verdict) == (
        "https://github.com/o/r/pull/7",
        opened,
        1200.0,
    )


# ── The runner with a stand-in ───────────────────────────────────────────────────────────────────────────────────────
class CountingWatcher:
    """Has its verdict on the `after`th look (None: never)."""

    def __init__(self, after: int | None) -> None:
        self.after, self.looks = after, 0
        self.record = Remediation(plan="ROLLBACK_DEPLOYMENT payment-service")

    def check(self) -> bool:
        self.looks += 1
        if self.looks == 2:
            raise OSError("the gateway blinked")  # one failed look changes nothing
        return self.after is not None and self.looks >= self.after


def run_with(watcher: CountingWatcher, watch_at_most: float = 1800) -> tuple[Any, FakeCluster, list[str]]:
    cluster, clock, lines = FakeCluster(), FakeClock(), []
    runner = Runner(
        cluster,
        FakePrometheus(lambda: 3.0 if "PAYMENT_FAILURE_RATE" in cluster.env["payment-service"] else None),
        FakeTraffic(),
        lambda: "CONFIRMED",
        cooldown=0,
        stand_in=lambda _s, _at: watcher,
        watch_at_most=watch_at_most,
        log=lines.append,
        sleep=clock.sleep,
        now=clock.now,
    )
    return runner.run(scenario()), cluster, lines


def test_the_fault_stays_in_until_the_agents_verdict() -> None:
    watcher = CountingWatcher(after=10)
    result, cluster, _ = run_with(watcher)
    assert watcher.looks == 10 and result.held_seconds == 10 * SAMPLE  # 300 s, not the scenario's 60
    assert result.passed and result.remediation == watcher.record
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]  # reverted after the verdict


def test_without_a_verdict_the_fault_goes_after_the_watch_and_the_run_still_passes() -> None:
    watcher = CountingWatcher(after=None)
    result, cluster, lines = run_with(watcher, watch_at_most=600)
    assert result.held_seconds == 600 and watcher.looks == 600 / SAMPLE
    assert result.passed  # the lab worked; the agent's part is reported, not a failure of the run
    assert "still in after 600 s, the longest it may stay: the fault goes now" in "\n".join(lines)
    assert "PAYMENT_FAILURE_RATE" not in cluster.env["payment-service"]


def test_a_quick_verdict_still_holds_the_fault_its_minimum() -> None:
    watcher = CountingWatcher(after=1)
    result, _, _ = run_with(watcher)
    assert result.held_seconds == 60 and watcher.looks == 1  # the scenario's duration; asked once, then left alone


# ── Its HTTP client against a stand-in for the gateway ───────────────────────────────────────────────────────────────
seen: list[tuple[str, str, str | None, Any]] = []  # method, path, Authorization, body


class Gateway(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: Any) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802 (http.server's name)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append(("POST", self.path, self.headers.get("Authorization"), body))
        if self.path == "/auth/token":
            ok = body == {"username": "admin", "password": "pw"}
            self._reply(200 if ok else 401, {"access_token": "tok"} if ok else {"title": "Unauthorized"})
        elif self.path == "/graphql":
            self._reply(200, {"data": {"incidents": {"edges": [{"node": {"id": "inc-1"}}]}}})
        elif self.path == "/api/incidents/inc-1/approve":
            self._reply(200, {"approval": "approved"})
        elif self.path == "/api/incidents/inc-2/approve":
            self._reply(409, {"detail": "the plan is now abc: look at it again"})
        else:
            self._reply(500, {"title": "boom"})

    def do_GET(self) -> None:  # noqa: N802
        seen.append(("GET", self.path, self.headers.get("Authorization"), None))
        self._reply(200, incident("inc-1"))

    def log_message(self, *_args: object) -> None:
        pass


@pytest.fixture
def gateway() -> Iterator[str]:
    seen.clear()
    server = HTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_it_logs_in_once_as_the_admin_and_reads_and_answers_through_the_gateway(gateway: str) -> None:
    shop = ShopIncidents(gateway, "pw")
    [read] = shop.all()
    shop.answer("inc-1", "approve", "0123456789ab")
    assert read["incident_id"] == "inc-1"
    assert [(m, p) for m, p, _, _ in seen] == [
        ("POST", "/auth/token"),
        ("POST", "/graphql"),
        ("GET", "/api/incidents/inc-1"),
        ("POST", "/api/incidents/inc-1/approve"),
    ]
    assert seen[0][2] is None and all(auth == "Bearer tok" for _, _, auth, _ in seen[1:])  # one login, then the token
    assert seen[-1][3] == {"plan_id": "0123456789ab"}


def test_a_refused_answer_says_why_and_a_broken_one_raises(gateway: str) -> None:
    shop = ShopIncidents(gateway, "pw")
    with pytest.raises(Refused, match="409: the plan is now abc: look at it again") as e:
        shop.answer("inc-2", "approve", "0123456789ab")
    assert e.value.status == 409
    with pytest.raises(OSError):  # a 500 is not an answer to wait out: the runner logs it and asks again
        shop.answer("inc-3", "reject", "0123456789ab")
