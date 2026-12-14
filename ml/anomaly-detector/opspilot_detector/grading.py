"""Step 8.5 (ADR 0023): the model and the three SLO rules, graded on the chaos scenarios.

One graded run = up to four clusters, each a folder as the `chaos` workflow saves it (chaos-results/):
- `C01.json`, … : the chaos runner's result per scenario (when the fault went in and was reverted, the root cause);
- `detector/incidents.jsonl`: every AnomalyDetected the model published, read back from Kafka (detector-report.sh);
- `detector/alerts.json`: Prometheus' `ALERTS` history of the three SLO rules over the run (detector-report.sh).

What counts was fixed before the first graded run (ADR 0023 decision 4):
- detected: an alarm between the fault going in and GRACE seconds after its revert;
- time to detect: from the fault going in to that first alarm;
- right service: the first alarm names the scenario's root cause (only where that is one of the four services);
- noisy before: an alarm in the BEFORE seconds before the fault (a false alarm: always-on can't score).
"""

from __future__ import annotations

import json
import statistics
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict

GRACE = 120  # seconds after the revert in which an alarm still belongs to the fault (its after-effects)
BEFORE = 300  # seconds before the fault: an alarm there is a false alarm
STEP = 15  # the resolution detector-report.sh reads ALERTS at (seconds): a longer gap ends a firing
RULES = ("LatencyP95AboveSLO", "ErrorRateAboveSLO", "SagaSlowerThanSLO")  # deploy/helm/monitoring/rules
TARGET = 10  # Phase 8: the model detects at least 10 of the 12 scenarios


class GradingError(ValueError):
    """A run folder that can't be graded (missing or broken files)."""


class Fault(BaseModel):
    """The part of a chaos runner result (chaos/opspilot_chaos/runner.py) that grading needs."""

    model_config = ConfigDict(extra="ignore")

    id: str
    root_service: str
    passed: bool
    injected_at: datetime | None = None  # None: refused or stopped before the fault went in
    reverted_at: datetime | None = None
    warmup_seconds: float = 0
    held_seconds: float = 0


class Alarm(BaseModel):
    at: datetime
    by: str  # the model: the service; a rule: its name
    service: str | None  # the service it names (a rule without a `job` label names none)


class Detection(BaseModel):
    detected: bool = False
    seconds: float | None = None  # fault in → first alarm
    by: str | None = None  # the first alarm's service or rule
    right_service: bool | None = None  # None: the root cause isn't one of the four services, or nothing detected
    noisy_before: bool = False


class Grade(BaseModel):
    id: str
    root_service: str
    lab_passed: bool  # the chaos runner's own verdict (its signal showed, reverted, the shop recovered)
    graded: bool  # False: the fault never went in, so there was nothing to detect
    model: Detection
    rules: Detection


class Summary(BaseModel):
    graded: int
    detected: int
    median_seconds: float | None
    right_service: int  # first alarm on the root cause ...
    root_is_a_service: int  # ... out of the graded scenarios whose root cause is one of the four services
    noisy_before: int


class Report(BaseModel):
    grades: list[Grade]
    model: Summary
    rules: Summary
    services: list[str]


def model_alarms(lines: list[str]) -> list[Alarm]:
    """incidents.jsonl: one AnomalyDetected envelope per line (B2.1), as the model published it."""
    alarms = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            payload = event["payload"]
            alarms.append(Alarm(at=event["occurredAt"], by=payload["service"], service=payload["service"]))
        except (ValueError, KeyError, TypeError) as e:
            raise GradingError(f"incidents line {number} is not an AnomalyDetected: {e}") from e
    return sorted(alarms, key=lambda a: a.at)


def rule_alarms(answer: dict, step: int = STEP) -> list[Alarm]:
    """alerts.json: Prometheus' query_range answer for ALERTS{alertstate="firing"} of the three rules. A series has a
    point every `step` seconds while its alert fires and none otherwise, so an alarm is where a run of points starts."""
    try:
        series = answer["data"]["result"]
    except (KeyError, TypeError) as e:
        raise GradingError(f"alerts.json is not a Prometheus range answer: {e}") from e
    alarms = []
    for one in series:
        labels = one["metric"]
        name = labels.get("alertname", "?")
        if name not in RULES:
            continue
        service = labels.get("job")
        previous: float | None = None
        for timestamp, _ in one["values"]:
            if previous is None or float(timestamp) - previous > 1.5 * step:  # a gap: firing again
                by = f"{name} ({service})" if service else name
                alarms.append(Alarm(at=datetime.fromtimestamp(float(timestamp), UTC), by=by, service=service))
            previous = float(timestamp)
    return sorted(alarms, key=lambda a: a.at)


def detect(fault: Fault, alarms: list[Alarm], services: list[str]) -> Detection:
    """ADR 0023's rules for one fault and one detector's alarms."""
    if fault.injected_at is None:
        return Detection()
    start = fault.injected_at
    end = (fault.reverted_at or start) + timedelta(seconds=GRACE)
    noisy = any(start - timedelta(seconds=BEFORE) <= a.at < start for a in alarms)
    during = [a for a in alarms if start <= a.at <= end]
    if not during:
        return Detection(noisy_before=noisy)
    first = during[0]
    right = (first.service == fault.root_service) if fault.root_service in services else None
    return Detection(
        detected=True,
        seconds=round((first.at - start).total_seconds(), 1),
        by=first.by,
        right_service=right,
        noisy_before=noisy,
    )


def _summary(grades: list[Grade], which: str, services: list[str]) -> Summary:
    graded = [g for g in grades if g.graded]
    found = [getattr(g, which) for g in graded]
    times = [d.seconds for d in found if d.detected and d.seconds is not None]
    return Summary(
        graded=len(graded),
        detected=sum(d.detected for d in found),
        median_seconds=statistics.median(times) if times else None,
        right_service=sum(bool(d.right_service) for d in found),
        root_is_a_service=sum(g.root_service in services for g in graded),
        noisy_before=sum(d.noisy_before for d in found),
    )


def _report(grades: list[Grade], services: list[str]) -> Report:
    grades = sorted(grades, key=lambda g: g.id)
    return Report(
        grades=grades,
        model=_summary(grades, "model", services),
        rules=_summary(grades, "rules", services),
        services=services,
    )


def grade(faults: list[Fault], model: list[Alarm], rules: list[Alarm], services: list[str]) -> Report:
    grades = [
        Grade(
            id=f.id,
            root_service=f.root_service,
            lab_passed=f.passed,
            graded=f.injected_at is not None,
            model=detect(f, model, services),
            rules=detect(f, rules, services),
        )
        for f in faults
    ]
    return _report(grades, services)


def load_run(folder: Path) -> tuple[list[Fault], list[Alarm], list[Alarm]]:
    """One cluster's chaos-results folder: its faults, the model's alarms and the rules' alarms."""
    results = sorted(folder.glob("C[0-9][0-9].json"))
    if not results:
        raise GradingError(f"{folder}: no chaos results (C01.json, …)")
    incidents, alerts = folder / "detector" / "incidents.jsonl", folder / "detector" / "alerts.json"
    for needed in (incidents, alerts):
        if not needed.is_file():
            raise GradingError(f"{needed} is missing (detector-report.sh writes it)")
    try:
        faults = [Fault.model_validate_json(f.read_text()) for f in results]
        answer = json.loads(alerts.read_text())
    except ValueError as e:
        raise GradingError(f"{folder}: {e}") from e
    return faults, model_alarms(incidents.read_text().splitlines()), rule_alarms(answer)


def grade_runs(folders: list[Path], services: list[str]) -> Report:
    """Several clusters of one graded run. Each cluster's alarms only grade its own faults."""
    grades: list[Grade] = []
    seen: set[str] = set()
    for folder in folders:
        faults, model, rules = load_run(folder)
        twice = seen & {f.id for f in faults}
        if twice:
            raise GradingError(f"{', '.join(sorted(twice))} graded twice ({folder})")
        seen |= {f.id for f in faults}
        grades += grade(faults, model, rules, services).grades
    return _report(grades, services)


def _cell(d: Detection, graded: bool) -> tuple[str, str, str]:
    if not graded:
        return "not run", "", ""
    noisy = " (alarm before)" if d.noisy_before else ""
    if not d.detected:
        return "✗" + noisy, "", ""
    mark = {True: " ✓", False: " ✗", None: ""}[d.right_service]
    return "✓" + noisy, f"{d.seconds:g} s", f"{d.by}{mark}"


def _line(name: str, s: Summary, target: str = "") -> str:
    median = f", median {s.median_seconds:g} s to detect" if s.median_seconds is not None else ""
    return (
        f"- **{name}: {s.detected} of {s.graded} detected**{target}{median}; first alarm on the root cause in "
        f"{s.right_service} of {s.root_is_a_service} (where it is one of the four services); "
        f"an alarm in the 5 min before a fault: {s.noisy_before}"
    )


def table(report: Report) -> str:
    """The run's result as markdown: one row per scenario, then the two summaries."""
    rows = [
        "| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for g in report.grades:
        model, rules = _cell(g.model, g.graded), _cell(g.rules, g.graded)
        rows.append(
            f"| {g.id} | {g.root_service} | {'✓' if g.lab_passed else '✗'} | " + " | ".join(model + rules) + " |"
        )
    met = "met" if report.model.detected >= TARGET else "missed"
    return "\n".join(
        [
            *rows,
            "",
            _line("Model (LSTM autoencoders)", report.model, f" (target ≥ {TARGET}: {met})"),
            _line("SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`)", report.rules),
            "",
            "✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault "
            f"going in and {GRACE} s after its revert; time from the fault going in (ADR 0023).",
        ]
    )
