"""Phase 10's acceptance in the chaos lab (step 10.6, ADR 0032 addendum 2): a stand-in for the admin.

While a fault is in, the runner calls `StandIn.check()` every 30 s. It reads the agent's incidents through the front
door, as the dashboard does, and answers the plan of an incident that is about this fault: one of its alarms came, or
the agent looked, after the fault went in. It logs in as the demo admin, so the gateway checks the ADMIN role as it
would for a person:

- it approves a plan that is one of the scenario's accepted remediations for its root service (the ground truth): what
  an admin who knew the answer would say yes to;
- it rejects every other plan, since a person wouldn't approve a wrong one and approving it could make things worse;
- it approves at most one plan per fault. A second rollback would put back the revision the first one replaced.

The runner keeps the fault in until that incident has its verdict (recovered or not), so a recovery can only come from
what the executor did, never from the fault being taken out. A script stands in for the person, and the results say
so: they record every answer as the stand-in's.

A fix pull request (10.4, ADR 0033) has its verdict once the sandbox's tests are done: a pull request opened (recorded
here, for a human to review; the stand-in never merges anything) or none. The shop isn't "recovered" by it either way.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from opspilot_chaos.scenario import Scenario

ADMIN = "admin"  # the demo user with the ADMIN role (DEMO_USERS_ENABLED in the lab, never in the cloud)
TIMEOUT = 10  # seconds per HTTP call
TOKEN_LIFE = 20 * 60  # the gateway's tokens last 30 min: log in again well before
LIST = "{ incidents(first: 50) { edges { node { id } } } }"  # the newest 50: a lab cluster has a handful


class Remediation(BaseModel):
    """What became of the fault's plan, for the results JSON and the run's summary page."""

    incident_id: str | None = None  # the incident whose plan was approved
    plan: str | None = None  # "ROLLBACK_DEPLOYMENT payment-service"
    seconds_to_approval: float | None = None  # from the fault going in
    rejected: list[str] = []  # plans turned down: "<incident>: ACTION target"
    status: str | None = None  # the incident's, once its verdict is in
    recovered: bool | None = None  # the agent's verdict: True, False, or None (none within the watch)
    verdict: str = ""  # the agent's own words: the recovery check's or the sandbox's, or why nothing was carried out
    seconds_to_verdict: float | None = None
    pull_request: str | None = None  # a fix plan's pull request, once opened (10.4)


class Refused(Exception):
    """The agent (or the gateway) said no to an answer: `status` 403, 404 or 409."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"{status}: {detail}")
        self.status = status


class Incidents(Protocol):
    def all(self) -> list[dict[str, Any]]:
        """Every incident, each whole (as GET /api/incidents/{id} answers)."""
        ...

    def answer(self, incident_id: str, decision: Literal["approve", "reject"], plan_id: str) -> None: ...


class ShopIncidents:
    """The agent's incidents through the front door (the gateway routes /graphql and /api/incidents to the agent)."""

    def __init__(self, base_url: str, password: str, clock: Callable[[], float] = time.monotonic) -> None:
        self._base = base_url.rstrip("/")
        self._password = password
        self._clock = clock
        self._token = ""
        self._token_at = 0.0

    def all(self) -> list[dict[str, Any]]:
        listed = self._call("POST", "/graphql", {"query": LIST})
        ids = [edge["node"]["id"] for edge in listed["data"]["incidents"]["edges"]]
        return [self._call("GET", f"/api/incidents/{i}") for i in ids]

    def answer(self, incident_id: str, decision: Literal["approve", "reject"], plan_id: str) -> None:
        self._call("POST", f"/api/incidents/{incident_id}/{decision}", {"plan_id": plan_id})

    def _login(self) -> str:
        if not self._token or self._clock() - self._token_at > TOKEN_LIFE:
            body = {"username": ADMIN, "password": self._password}
            self._token = self._call("POST", "/auth/token", body, auth=False)["access_token"]
            self._token_at = self._clock()
        return self._token

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None, auth: bool = True) -> Any:
        headers = {"Content-Type": "application/json"}
        if auth:  # reads too: then the gateway counts them against the admin, not against the runner's address
            headers["Authorization"] = f"Bearer {self._login()}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self._base}{path}", data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:  # noqa: S310 (our own shop)
                return json.load(reply)
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 409):
                raise Refused(e.code, _detail(e)) from e
            raise


class StandIn:
    """Answers one fault's plan and waits for its verdict; `record` says what happened."""

    def __init__(
        self,
        incidents: Incidents,
        scenario: Scenario,
        injected_at: datetime,
        log: Callable[[str], None] = print,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._incidents = incidents
        self._truth = scenario.ground_truth
        self._injected_at = injected_at
        self._log = log
        self._clock = clock
        self.record = Remediation()

    def check(self) -> bool:
        """One look. True once the approved plan's incident has its verdict: the fault may go."""
        for incident in self._incidents.all():
            if not self._about_the_fault(incident):
                continue
            iid = str(incident["incident_id"])
            if iid == self.record.incident_id:
                if incident.get("recovered") is not None:
                    self._finish(incident)
                    return True
                continue
            plan, pid = incident.get("plan"), incident.get("plan_id")
            if incident.get("approval") != "pending" or not plan or not pid:  # answered plans aren't pending
                continue
            self._answer(iid, str(pid), f"{plan['action']} {plan['target']}", plan)
        return False

    def _answer(self, iid: str, pid: str, what: str, plan: dict[str, Any]) -> None:
        right = plan["action"] in self._truth.remediation and plan["target"] == self._truth.root_service
        approve = right and self.record.incident_id is None
        try:
            self._incidents.answer(iid, "approve" if approve else "reject", pid)
        except Refused as e:  # the incident is busy, or its plan changed meanwhile: look again next round
            self._log(f"      the agent didn't take the answer to {what} on {iid} ({e}): next round")
            return
        if approve:
            self.record.incident_id, self.record.plan = iid, what
            self.record.seconds_to_approval = self._since_the_fault()
            self._log(f"      plan {pid} on {iid}: {what}, approved by the stand-in for the admin")
            return
        if right:
            why = "one plan per fault is approved"
        else:
            why = f"not {' or '.join(self._truth.remediation)} for {self._truth.root_service}"
        self.record.rejected.append(f"{iid}: {what}")
        self._log(f"      plan {pid} on {iid}: {what}, rejected by the stand-in ({why})")

    def _finish(self, incident: dict[str, Any]) -> None:
        self.record.status = incident.get("status")
        self.record.recovered = bool(incident["recovered"])
        steps = ("execute", "verify_recovery", "verify_fix")
        words = [e["summary"] for e in incident.get("timeline", []) if e.get("step") in steps]
        self.record.verdict = words[-1] if words else ""
        self.record.pull_request = incident.get("pull_request") or None
        self.record.seconds_to_verdict = self._since_the_fault()
        self._log(f"      the agent's verdict: {self.record.status}: {self.record.verdict}")

    def _about_the_fault(self, incident: dict[str, Any]) -> bool:
        """An alert that came after the fault went in (an earlier incident joined by it counts too: 5-min dedup), or a
        look at a moment after it. In C08 on 2026-12-29 the only alarm came 78 s before the fault, the look 85 s after
        it: the right plan waited 27 minutes for an answer, on a page where an admin would have seen it."""
        times = [_when(a.get("occurred_at")) for a in incident.get("alerts", [])]
        times.append(_when(incident.get("look_at")))
        return any(t is not None and t >= self._injected_at for t in times)

    def _since_the_fault(self) -> float:
        return round((self._clock() - self._injected_at).total_seconds(), 1)


def _when(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _detail(error: urllib.error.HTTPError) -> str:
    try:
        body = json.load(error)
    except (ValueError, OSError):
        return error.reason if isinstance(error.reason, str) else "no detail"
    return str(body.get("detail") or body.get("title") or body)[:200]
