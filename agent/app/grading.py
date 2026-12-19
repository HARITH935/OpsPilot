"""Step 9.6 (ADR 0027): the agent graded on the chaos scenarios.

One graded run = up to four clusters, each a folder as the `chaos` workflow saves it (chaos-results/):
- `C01.json`, … : the chaos runner's result per scenario (when the fault went in and was reverted, its ground truth);
- `detector/incidents.jsonl`: every AnomalyDetected the detector published, read back from Kafka (detector-report.sh);
- `agent/incidents.jsonl`: every incident the agent holds, in its final state, one per line (agent-report.sh);
- `agent/status.json` (optional): the agent's /status, for the model calls it made.

What counts was fixed before the first graded run (ADR 0027, Harith's choices of 2026-12-16):
- the alert: the first AnomalyDetected between the fault going in and GRACE seconds after its revert (ADR 0023's
  window: the detector's own detection);
- the incident: the agent's incident that holds that alert, as it ended;
- correct: `diagnosed` (a root cause the review supports at ≥ 0.7) with exactly the scenario's root service AND
  category, and every evidence id it cites is in the incident's evidence;
- reported beside it, not counted: the right service alone, an escalated incident's best guess, an incident opened
  by an alarm before the fault, the time from the fault to the conclusion, tokens.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.state import Hypothesis, IncidentState

GRACE = 120  # seconds after the revert in which an alarm still belongs to the fault (ADR 0023 decision 4)
TARGET = 8  # Phase 9: the right root cause with cited evidence on at least 8 of the 12 scenarios
CONCLUDED = ("diagnosed", "escalated", "resolved")

Outcome = Literal[
    "correct",  # diagnosed: the right service and category, grounded
    "wrong",  # diagnosed, but another service or category (or a citation that isn't in the evidence)
    "escalated",  # no root cause the review supports: handed to a human with a best guess (or none)
    "unfinished",  # the incident was still being investigated when the report was taken
    "not investigated",  # the alert never reached an incident: the agent missed it
    "no alert",  # the detector raised nothing in the window: nothing for the agent to investigate
    "not run",  # the fault never went in
]


class GradingError(ValueError):
    """A run folder that can't be graded (missing or broken files)."""


class Fault(BaseModel):
    """The part of a chaos runner result (chaos/opspilot_chaos/runner.py) that grading needs."""

    model_config = ConfigDict(extra="ignore")

    id: str
    root_service: str
    category: str = ""  # written by the runner since 9.6
    passed: bool
    injected_at: datetime | None = None  # None: refused or stopped before the fault went in
    reverted_at: datetime | None = None


class Alarm(BaseModel):
    """One AnomalyDetected as the detector published it."""

    event_id: str
    at: datetime
    service: str


class Answer(BaseModel):
    """What the agent said: its root cause, or an escalated incident's best guess."""

    service: str
    category: str
    confidence: float
    guess: bool  # True: an escalated incident's best guess, not a conclusion
    grounded: bool  # it cites at least one id, and every id it cites is in the incident's evidence


class Grade(BaseModel):
    id: str
    root_service: str
    category: str
    lab_passed: bool  # the chaos runner's own verdict (its signal showed, reverted, the shop recovered)
    graded: bool  # False: the fault never went in
    outcome: Outcome
    alert_service: str | None = None  # the first alert in the window: the service the detector named ...
    alert_seconds: float | None = None  # ... and how long after the fault went in
    incident: str | None = None
    opened_before: bool = False  # the incident's first alert came before the fault (a false alarm it joined)
    status: str | None = None
    answer: Answer | None = None
    right_service: bool = False  # the answer (conclusion or best guess) names the root service
    seconds_to_conclusion: float | None = None  # fault in → the incident's last conclusion
    tokens: int = 0
    probes: int = 0


class IncidentLine(BaseModel):
    """Every incident the agent held, also the ones no fault explains (false alarms): what each cost."""

    cluster: str
    incident: str
    first_alert: datetime
    services: list[str]
    status: str
    answer: Answer | None
    scenario: str | None  # the scenario in whose window one of its alerts fell; None: only false alarms
    tokens: int
    probes: int


class Summary(BaseModel):
    graded: int
    correct: int
    target: int = TARGET
    alerted: int  # the detector raised an alert in the window
    investigated: int  # ... and the agent's incident holds it
    diagnosed: int
    escalated: int
    right_service: int  # the answer names the root service, conclusion or guess
    escalated_guess_right: int  # escalated, but the best guess had the service and category
    opened_before: int
    median_seconds_to_conclusion: float | None  # of the correct ones
    incidents: int  # every incident of the run, false alarms too
    false_alarm_incidents: int  # incidents none of whose alerts falls in a scenario's window
    tokens: int  # all incidents together
    model_calls: int | None  # from the agents' /status, if every cluster saved it
    citations: int  # ids cited by every hypothesis of every incident ...
    citations_found: int  # ... and those that are in the incident's evidence (B7's evidence-grounding rate)


class Report(BaseModel):
    grades: list[Grade]
    incidents: list[IncidentLine]
    summary: Summary


# ── Reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def alarms_of(lines: list[str]) -> list[Alarm]:
    """incidents.jsonl: one AnomalyDetected envelope per line (B2.1), as the detector published it."""
    found = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            found.append(Alarm(event_id=event["eventId"], at=event["occurredAt"], service=event["payload"]["service"]))
        except (ValueError, KeyError, TypeError) as e:
            raise GradingError(f"detector incidents line {number} is not an AnomalyDetected: {e}") from e
    return sorted(found, key=lambda a: a.at)


def incidents_of(lines: list[str]) -> list[IncidentState]:
    """agent/incidents.jsonl: one incident's state per line, as GET /api/incidents/{id} answers it."""
    found = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            found.append(IncidentState.model_validate_json(line))
        except ValidationError as e:
            raise GradingError(f"agent incidents line {number} is not an incident: {e}") from e
    return found


def load_run(folder: Path) -> tuple[list[Fault], list[Alarm], list[IncidentState], int | None]:
    """One cluster's chaos-results folder: its faults, the detector's alarms, the agent's incidents, its model calls."""
    results = sorted(folder.glob("C[0-9][0-9].json"))
    if not results:
        raise GradingError(f"{folder}: no chaos results (C01.json, …)")
    alarms, incidents = folder / "detector" / "incidents.jsonl", folder / "agent" / "incidents.jsonl"
    for needed, by in ((alarms, "detector-report.sh"), (incidents, "agent-report.sh")):
        if not needed.is_file():
            raise GradingError(f"{needed} is missing ({by} writes it)")
    try:
        faults = [Fault.model_validate_json(f.read_text()) for f in results]
    except ValidationError as e:
        raise GradingError(f"{folder}: {e}") from e
    calls = None
    status = folder / "agent" / "status.json"
    if status.is_file():
        try:
            calls = int(((json.loads(status.read_text()) or {}).get("llm") or {}).get("calls", 0))
        except (ValueError, TypeError, AttributeError) as e:
            raise GradingError(f"{status}: {e}") from e
    return faults, alarms_of(alarms.read_text().splitlines()), incidents_of(incidents.read_text().splitlines()), calls


# ── Grading ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def window(fault: Fault) -> tuple[datetime, datetime] | None:
    if fault.injected_at is None:
        return None
    return fault.injected_at, (fault.reverted_at or fault.injected_at) + timedelta(seconds=GRACE)


def answer_of(state: IncidentState) -> Answer | None:
    """The root cause if the agent concluded one, else (escalated) its best guess: the first surviving hypothesis."""
    best: Hypothesis | None = state.root_cause or (state.hypotheses[0] if state.hypotheses else None)
    if best is None:
        return None
    ids = {e.data_ref for e in state.evidence}
    return Answer(
        service=best.root_service,
        category=best.category,
        confidence=best.confidence,
        guess=state.root_cause is None,
        grounded=bool(best.supporting) and set(best.supporting) <= ids,
    )


def concluded_at(state: IncidentState) -> datetime | None:
    """When the incident's last conclusion was reached (its newest "conclude" step)."""
    times = [entry.at for entry in state.timeline if entry.step == "conclude"]
    return max(times) if times else None


def acted_on(state: IncidentState) -> bool:
    """An admin approved a plan for this diagnosis (10.3). An escalation after that says the fix didn't take, not that
    the agent had no diagnosis: the diagnosis is graded as one (ADR 0032 decision 10)."""
    return state.approval == "approved" and state.plan is not None and state.root_cause is not None


def probes_of(state: IncidentState) -> int:
    """Every probe the incident ran. `state.probes` counts only its newest look's since 9.7 (ADR 0028); the report
    keeps counting per incident, as for the first graded run."""
    return sum(1 for entry in state.timeline if entry.step == "probe")


def grade_fault(fault: Fault, alarms: list[Alarm], incidents: list[IncidentState]) -> Grade:
    """ADR 0027's rules for one fault, one cluster's alarms and the agent's incidents there."""
    base = Grade(
        id=fault.id,
        root_service=fault.root_service,
        category=fault.category,
        lab_passed=fault.passed,
        graded=fault.injected_at is not None,
        outcome="not run",
    )
    span = window(fault)
    if span is None:
        return base
    start, end = span
    first = next((a for a in alarms if start <= a.at <= end), None)
    if first is None:
        return base.model_copy(update={"outcome": "no alert"})
    alerted = {
        "alert_service": first.service,
        "alert_seconds": round((first.at - start).total_seconds(), 1),
    }
    state = next((s for s in incidents if any(a.event_id == first.event_id for a in s.alerts)), None)
    if state is None:
        return base.model_copy(update={**alerted, "outcome": "not investigated"})
    answer = answer_of(state)
    done = concluded_at(state)
    outcome: Outcome
    if state.status not in CONCLUDED:
        outcome = "unfinished"
    elif state.status == "escalated" and not acted_on(state):
        outcome = "escalated"
    elif (
        answer is not None
        and not answer.guess
        and answer.grounded
        and (answer.service, answer.category) == (fault.root_service, fault.category)
    ):
        outcome = "correct"
    else:
        outcome = "wrong"
    return base.model_copy(
        update={
            **alerted,
            "outcome": outcome,
            "incident": state.incident_id,
            "opened_before": min(a.occurred_at for a in state.alerts) < start,
            "status": state.status,
            "answer": answer,
            "right_service": answer is not None and answer.service == fault.root_service,
            "seconds_to_conclusion": round((done - start).total_seconds(), 1) if done and done >= start else None,
            "tokens": state.token_usage,
            "probes": probes_of(state),
        }
    )


def incident_lines(cluster: str, faults: list[Fault], incidents: list[IncidentState]) -> list[IncidentLine]:
    lines = []
    for state in incidents:
        first = min((a.occurred_at for a in state.alerts), default=None)
        if first is None:
            continue
        times = [a.occurred_at for a in state.alerts]  # any alert in a fault's window ties it to that scenario
        scenario = next((f.id for f in faults if (w := window(f)) and any(w[0] <= t <= w[1] for t in times)), None)
        lines.append(
            IncidentLine(
                cluster=cluster,
                incident=state.incident_id,
                first_alert=first,
                services=state.affected_services,
                status=state.status,
                answer=answer_of(state),
                scenario=scenario,
                tokens=state.token_usage,
                probes=probes_of(state),
            )
        )
    return sorted(lines, key=lambda line: (line.cluster, line.first_alert))


def citations(incidents: list[IncidentState]) -> tuple[int, int]:
    """Every id cited by every hypothesis (and root cause) of every incident, and how many are in its evidence."""
    cited = found = 0
    for state in incidents:
        ids = {e.data_ref for e in state.evidence}
        extra = state.root_cause is not None and state.root_cause not in state.hypotheses
        claims = [*state.hypotheses, *([state.root_cause] if extra and state.root_cause else [])]  # each claim once
        for claim in claims:
            for ref in [*claim.supporting, *claim.contradicting]:
                cited += 1
                found += ref in ids
    return cited, found


def summarise(grades: list[Grade], lines: list[IncidentLine], calls: int | None, cited: tuple[int, int]) -> Summary:
    graded = [g for g in grades if g.graded]
    times = [g.seconds_to_conclusion for g in graded if g.outcome == "correct" and g.seconds_to_conclusion is not None]
    return Summary(
        graded=len(graded),
        correct=sum(g.outcome == "correct" for g in graded),
        alerted=sum(g.alert_service is not None for g in graded),
        investigated=sum(g.incident is not None for g in graded),
        diagnosed=sum(g.outcome in ("correct", "wrong") for g in graded),  # a diagnosis, whatever became of its fix
        escalated=sum(g.outcome == "escalated" for g in graded),
        right_service=sum(g.right_service for g in graded),
        escalated_guess_right=sum(
            g.outcome == "escalated"
            and g.answer is not None
            and (g.answer.service, g.answer.category) == (g.root_service, g.category)
            for g in graded
        ),
        opened_before=sum(g.opened_before for g in graded),
        median_seconds_to_conclusion=statistics.median(times) if times else None,
        incidents=len(lines),
        false_alarm_incidents=sum(line.scenario is None for line in lines),
        tokens=sum(line.tokens for line in lines),
        model_calls=calls,
        citations=cited[0],
        citations_found=cited[1],
    )


def grade_runs(folders: list[Path]) -> Report:
    """Several clusters of one graded run. Each cluster's alarms and incidents only grade its own faults."""
    grades: list[Grade] = []
    lines: list[IncidentLine] = []
    seen: set[str] = set()
    calls: int | None = 0
    cited = [0, 0]
    for folder in folders:
        faults, alarms, incidents, made = load_run(folder)
        twice = seen & {f.id for f in faults}
        if twice:
            raise GradingError(f"{', '.join(sorted(twice))} graded twice ({folder})")
        seen |= {f.id for f in faults}
        grades += [grade_fault(f, alarms, incidents) for f in faults]
        lines += incident_lines(folder.name, faults, incidents)
        calls = None if calls is None or made is None else calls + made  # all clusters' or nothing
        for i, n in enumerate(citations(incidents)):
            cited[i] += n
    grades.sort(key=lambda g: g.id)
    return Report(grades=grades, incidents=lines, summary=summarise(grades, lines, calls, (cited[0], cited[1])))


# ── The table ────────────────────────────────────────────────────────────────────────────────────────────────────────
MARK = {
    "correct": "✓",
    "wrong": "✗",
    "escalated": "escalated",
    "unfinished": "unfinished",
    "not investigated": "not investigated",
    "no alert": "no alert",
    "not run": "not run",
}


def _said(answer: Answer | None) -> str:
    if answer is None:
        return ""
    grounded = "" if answer.grounded else ", uncited"
    guess = "best guess: " if answer.guess else ""
    return f"{guess}{answer.service}, {answer.category} ({answer.confidence:.2f}{grounded})"


def table(report: Report) -> str:
    """The run's result as markdown: one row per scenario, the summary, then every incident the agent held."""
    rows = [
        "| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for g in report.grades:
        alert = f"{g.alert_service}, {g.alert_seconds:g} s" if g.alert_service and g.alert_seconds is not None else ""
        if g.opened_before:
            alert += " (joined an incident opened before the fault)"
        seconds = f"{g.seconds_to_conclusion:g} s" if g.seconds_to_conclusion is not None else ""
        rows.append(
            f"| {g.id} | {g.root_service}, {g.category} | {'✓' if g.lab_passed else '✗'} | {alert} | "
            f"{_said(g.answer)} | {MARK[g.outcome]} | {seconds} | {g.tokens or ''} |"
        )
    s = report.summary
    met = "met" if s.correct >= s.target else "missed"
    median = (
        f"; median {s.median_seconds_to_conclusion:g} s from the fault to a correct conclusion"
        if (s.median_seconds_to_conclusion is not None)
        else ""
    )
    calls = f", {s.model_calls} model calls" if s.model_calls is not None else ""
    rate = f"{s.citations_found} of {s.citations}" if s.citations else "none cited"
    incidents = [
        "| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |",
        "|---|---|---|---|---|---|---|---|",
        *(
            f"| {line.cluster} | {line.incident[:8]} | {line.first_alert:%H:%M:%S} | {', '.join(line.services)} | "
            f"{line.scenario or 'none (a false alarm)'} | {line.status} | {_said(line.answer)} | {line.tokens or ''} |"
            for line in report.incidents
        ),
    ]
    return "\n".join(
        [
            *rows,
            "",
            f"- **The agent: {s.correct} of {s.graded} correct** (target ≥ {s.target}: {met}){median}",
            f"- The detector alerted on {s.alerted}; the agent's incident held the alert in {s.investigated}; "
            f"diagnosed {s.diagnosed}, escalated {s.escalated} (best guess right in {s.escalated_guess_right})",
            f"- The right root service (conclusion or guess): {s.right_service} of {s.graded}; incidents opened by an "
            f"alarm before the fault: {s.opened_before}",
            f"- Every incident: {s.incidents} ({s.false_alarm_incidents} outside any fault's window), "
            f"{s.tokens} tokens{calls}; cited ids found in the evidence: {rate}",
            "",
            "Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, "
            "every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to "
            f"{GRACE} s after its revert (ADR 0027).",
            "",
            *incidents,
        ]
    )
