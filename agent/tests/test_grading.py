"""The agent's grading on the chaos scenarios (step 9.6, ADR 0027): the rules fixed before the first graded run.

Each case is one cluster folder as the chaos workflow saves it, made by hand: the runner's results, the detector's
alerts, the agent's incidents (as GET /api/incidents/{id} answers them)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import T0, make_alert, raw_alert

import grade
from app.grading import GradingError, grade_runs, table
from app.state import Evidence, Hypothesis, IncidentState, RemediationPlan, TimelineEntry

IN = T0 + timedelta(minutes=12)  # the fault goes in after the warm-up
OUT = IN + timedelta(minutes=7)  # held 7 minutes (ADR 0023)


def fault(
    cid: str, service: str, category: str, at: datetime | None = IN, out: datetime | None = OUT
) -> dict[str, Any]:
    return {
        "id": cid,
        "root_service": service,
        "category": category,
        "passed": True,
        "started_at": T0.isoformat(),
        "injected_at": at.isoformat() if at else None,
        "reverted_at": out.isoformat() if out else None,
        "errors": [],
    }


def evidence(ref: str) -> Evidence:
    return Evidence(source="metrics", summary="s", query="q", data_ref=ref, timestamp=IN)


def claim(service: str, category: str, confidence: float = 0.8, cites: tuple[str, ...] = ("metrics:1",)) -> Hypothesis:
    return Hypothesis(
        id="h1",
        statement="because",
        root_service=service,
        category=category,
        confidence=confidence,
        supporting=list(cites),
        contradicting=[],
    )


def incident(
    iid: str,
    events: list[tuple[str, str, datetime]],
    *,
    status: str = "diagnosed",
    said: Hypothesis | None = None,
    concluded: datetime | None = None,
    tokens: int = 20_000,
) -> IncidentState:
    """An incident as it ended: its alerts (event id, service, when), the answer and when it concluded."""
    hypotheses = [said] if said else []
    return IncidentState(
        incident_id=iid,
        alerts=[make_alert(e, s, at=when) for e, s, when in events],
        status=status,  # type: ignore[arg-type]
        affected_services=list(dict.fromkeys(s for _, s, _ in events)),
        evidence=[evidence("metrics:1"), evidence("k8s:2")],
        hypotheses=hypotheses,
        root_cause=said if status == "diagnosed" else None,
        timeline=[TimelineEntry(at=concluded, step="conclude", summary="…")] if concluded else [],
        token_usage=tokens,
        probes=1,
    )


def cluster(
    folder: Path,
    faults: list[dict[str, Any]],
    alerts: list[tuple[str, str, datetime]],
    incidents: list[IncidentState],
    calls: int | None = 5,
) -> Path:
    (folder / "detector").mkdir(parents=True)
    (folder / "agent").mkdir()
    for f in faults:
        (folder / f"{f['id']}.json").write_text(json.dumps(f))
    lines = [json.dumps(raw_alert(e, s, ("cpu_cores",), when)) for e, s, when in alerts]
    (folder / "detector" / "incidents.jsonl").write_text("\n".join(lines) + "\n")
    (folder / "agent" / "incidents.jsonl").write_text(
        "".join(state.model_dump_json() + "\n" for state in incidents)  # as agent-report.sh writes them
    )
    if calls is not None:
        (folder / "agent" / "status.json").write_text(json.dumps({"llm": {"calls": calls, "tokens": 1}}))
    return folder


def at(seconds: float) -> datetime:
    return IN + timedelta(seconds=seconds)


def test_the_right_service_and_category_diagnosed_and_cited_is_correct(tmp_path: Path) -> None:
    run = cluster(
        tmp_path / "C04-C06",
        [fault("C05", "order-service", "faulty_release")],
        [("e1", "order-service", at(74))],
        [
            incident(
                "i1",
                [("e1", "order-service", at(74))],
                said=claim("order-service", "faulty_release"),
                concluded=at(160),
            )
        ],
    )
    report = grade_runs([run])
    (g,) = report.grades
    assert g.outcome == "correct" and g.right_service and not g.opened_before
    assert g.alert_service == "order-service" and g.alert_seconds == 74.0 and g.seconds_to_conclusion == 160.0
    s = report.summary
    assert (s.graded, s.correct, s.alerted, s.investigated, s.diagnosed) == (1, 1, 1, 1, 1)
    assert s.median_seconds_to_conclusion == 160.0 and s.model_calls == 5 and s.tokens == 20_000
    assert (s.citations, s.citations_found) == (1, 1)


@pytest.mark.parametrize(
    ("said", "why"),
    [
        (claim("order-service", "config_error"), "the right service, another category"),
        (claim("api-gateway", "faulty_release"), "the right category, another service"),
        (claim("order-service", "faulty_release", cites=("metrics:9",)), "a citation that isn't in the evidence"),
        (claim("order-service", "faulty_release", cites=()), "nothing cited"),
    ],
)
def test_anything_less_is_wrong(tmp_path: Path, said: Hypothesis, why: str) -> None:
    run = cluster(
        tmp_path / "c",
        [fault("C05", "order-service", "faulty_release")],
        [("e1", "order-service", at(74))],
        [incident("i1", [("e1", "order-service", at(74))], said=said, concluded=at(160))],
    )
    (g,) = grade_runs([run]).grades
    assert g.outcome == "wrong", why
    assert g.right_service == (said.root_service == "order-service")


def test_an_escalated_incident_is_not_correct_even_when_its_guess_is(tmp_path: Path) -> None:
    run = cluster(
        tmp_path / "c",
        [
            fault("C07", "inventory-service", "slow_consumer"),
            fault(
                "C08",
                "inventory-service",
                "resource_saturation",
                at=IN + timedelta(minutes=30),
                out=OUT + timedelta(minutes=30),
            ),
        ],
        [("e1", "inventory-service", at(15)), ("e2", "inventory-service", at(30 * 60 + 40))],
        [
            incident(
                "i1",
                [("e1", "inventory-service", at(15))],
                status="escalated",
                said=claim("inventory-service", "slow_consumer", 0.6),
                concluded=at(200),
            ),
            incident("i2", [("e2", "inventory-service", at(30 * 60 + 40))], status="escalated"),  # no hypothesis
        ],
    )
    report = grade_runs([run])
    guessed, nothing = report.grades
    assert guessed.outcome == "escalated" and guessed.answer is not None and guessed.answer.guess
    assert guessed.right_service and nothing.answer is None and not nothing.right_service
    assert report.summary.escalated == 2 and report.summary.escalated_guess_right == 1
    assert report.summary.correct == 0 and report.summary.median_seconds_to_conclusion is None


@pytest.mark.parametrize("status", ["resolved", "escalated"])
def test_a_diagnosis_whose_plan_was_carried_out_is_graded_as_a_diagnosis(tmp_path: Path, status: str) -> None:
    """10.3, ADR 0032 decision 10: after an approved plan the incident ends resolved, or escalated if the fix didn't
    take. Either way the agent had concluded a diagnosis before the action: it is graded as one."""
    said = claim("payment-service", "config_error")
    state = incident("i1", [("e1", "payment-service", at(30))], said=said, concluded=at(120))
    plan = RemediationPlan(
        action="ROLLBACK_DEPLOYMENT", target="payment-service", params={}, risk="medium", rationale="r"
    )
    state = state.model_copy(update={"status": status, "root_cause": said, "plan": plan, "approval": "approved"})
    run = cluster(
        tmp_path / "c", [fault("C01", "payment-service", "config_error")], [("e1", "payment-service", at(30))], [state]
    )
    report = grade_runs([run])
    (g,) = report.grades
    assert g.outcome == "correct" and g.status == status
    assert (report.summary.diagnosed, report.summary.escalated) == (1, 0)
    unapproved = state.model_copy(update={"status": "escalated", "approval": "pending"})  # an escalation is still one
    run2 = cluster(
        tmp_path / "d",
        [fault("C01", "payment-service", "config_error")],
        [("e1", "payment-service", at(30))],
        [unapproved],
    )
    assert grade_runs([run2]).grades[0].outcome == "escalated"


def test_the_first_alert_of_the_window_decides_which_incident_is_graded(tmp_path: Path) -> None:
    """Alerts before the fault or after revert + 120 s don't count; the first one inside does, even if a later one
    went to an incident with a better answer."""
    run = cluster(
        tmp_path / "c",
        [fault("C11", "order-service", "transient")],
        [
            ("before", "inventory-service", at(-400)),  # more than 5 min before: its own incident
            ("first", "api-gateway", at(70)),
            ("second", "order-service", at(400)),  # in the window too, but not the first
            ("late", "order-service", OUT + timedelta(seconds=121)),  # after the window
        ],
        [
            incident("i0", [("before", "inventory-service", at(-400))], said=claim("inventory-service", "transient")),
            incident(
                "i1", [("first", "api-gateway", at(70))], said=claim("api-gateway", "transient"), concluded=at(150)
            ),
            incident(
                "i2",
                [("late", "order-service", OUT + timedelta(seconds=121))],
                said=claim("order-service", "transient"),
            ),
            incident(  # the right answer, from the window's second alert: not the one graded
                "i3",
                [("second", "order-service", at(400))],
                said=claim("order-service", "transient"),
                concluded=at(500),
            ),
        ],
    )
    report = grade_runs([run])
    (g,) = report.grades
    assert g.incident == "i1" and g.alert_service == "api-gateway" and g.outcome == "wrong"
    assert [(line.incident, line.scenario) for line in report.incidents] == [
        ("i0", None),
        ("i1", "C11"),
        ("i3", "C11"),
        ("i2", None),
    ]
    assert report.summary.incidents == 4 and report.summary.false_alarm_incidents == 2


def test_an_incident_opened_by_an_alarm_before_the_fault_is_still_the_one_graded(tmp_path: Path) -> None:
    """C07 in 8.5's run: inventory alarmed 2 min before the fault; the fault's alert joined that incident."""
    events = [("noise", "inventory-service", at(-120)), ("fault", "inventory-service", at(15))]
    run = cluster(
        tmp_path / "c",
        [fault("C07", "inventory-service", "slow_consumer")],
        events,
        [incident("i1", events, status="diagnosed", said=claim("inventory-service", "transient"), concluded=at(-30))],
    )
    report = grade_runs([run])
    (g,) = report.grades
    assert report.incidents[0].scenario == "C07"  # its fault's incident, not a false alarm
    assert report.summary.false_alarm_incidents == 0
    assert g.opened_before and g.outcome == "wrong" and g.seconds_to_conclusion is None  # concluded before the fault


@pytest.mark.parametrize(
    ("faults", "alerts", "incidents", "expected"),
    [
        ([fault("C08", "inventory-service", "resource_saturation")], [], [], "no alert"),
        (
            [fault("C08", "inventory-service", "resource_saturation")],
            [("e1", "inventory-service", at(5))],
            [],
            "not investigated",
        ),
        ([fault("C08", "inventory-service", "resource_saturation", at=None, out=None)], [], [], "not run"),
    ],
)
def test_no_alert_no_incident_no_fault(
    tmp_path: Path, faults: list[dict[str, Any]], alerts: list[Any], incidents: list[IncidentState], expected: str
) -> None:
    (g,) = grade_runs([cluster(tmp_path / "c", faults, alerts, incidents)]).grades
    assert g.outcome == expected and not g.right_service
    assert g.graded == (expected != "not run")


def test_an_incident_still_being_investigated_is_unfinished(tmp_path: Path) -> None:
    run = cluster(
        tmp_path / "c",
        [fault("C01", "payment-service", "config_error")],
        [("e1", "payment-service", at(76))],
        [incident("i1", [("e1", "payment-service", at(76))], status="investigating")],
    )
    assert grade_runs([run]).grades[0].outcome == "unfinished"


def test_four_clusters_one_table_and_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runs = []
    for n, (cid, service, category) in enumerate(
        [
            ("C01", "payment-service", "config_error"),
            ("C05", "order-service", "faulty_release"),
            ("C09", "redis", "dependency_down"),
            ("C12", "payment-service", "external_dependency"),
        ]
    ):
        event = (f"e{n}", service, at(60))
        said = claim(service, category) if n != 3 else claim(service, "config_error")
        runs.append(
            cluster(
                tmp_path / f"cluster-{n}",
                [fault(cid, service, category)],
                [event],
                [incident(f"i{n}", [event], said=said, concluded=at(130 + n))],
                calls=4,
            )
        )
    report = grade_runs(runs)
    assert [g.id for g in report.grades] == ["C01", "C05", "C09", "C12"]
    assert report.summary.correct == 3 and report.summary.model_calls == 16
    text = table(report)
    assert "**The agent: 3 of 4 correct** (target ≥ 8: missed)" in text
    assert (
        "| C09 | redis, dependency_down | ✓ | redis, 60 s | redis, dependency_down (0.80) | ✓ | 132 s | 20000 |" in text
    )
    assert "best guess:" not in text  # every answer a conclusion

    out = tmp_path / "out"
    assert grade.main([*(arg for r in runs for arg in ("--run", str(r))), "--out", str(out)]) == 0
    assert json.loads((out / "agent-grades.json").read_text())["summary"]["correct"] == 3
    assert (out / "agent-grades.md").read_text() == text + "\n" and text in capsys.readouterr().out


def test_unreadable_input_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = [fault("C11", "order-service", "transient")]
    with pytest.raises(GradingError, match="no chaos results"):
        grade_runs([tmp_path])
    missing = cluster(tmp_path / "a", good, [], [])
    (missing / "agent" / "incidents.jsonl").unlink()
    with pytest.raises(GradingError, match="agent-report.sh writes it"):
        grade_runs([missing])
    broken = cluster(tmp_path / "b", good, [], [])
    (broken / "agent" / "incidents.jsonl").write_text('{"incident_id": 3}\n')
    with pytest.raises(GradingError, match="line 1 is not an incident"):
        grade_runs([broken])
    twice = [cluster(tmp_path / "c", good, [], []), cluster(tmp_path / "d", good, [], [])]
    with pytest.raises(GradingError, match="C11 graded twice"):
        grade_runs(twice)
    no_status = cluster(tmp_path / "e", [fault("C12", "payment-service", "external_dependency")], [], [], calls=None)
    assert grade_runs([twice[0], no_status]).summary.model_calls is None  # not every cluster's: no total
    assert grade.main(["--run", str(tmp_path / "missing"), "--out", str(tmp_path / "o")]) == 1
    assert "cannot grade" in capsys.readouterr().err


def test_an_alert_soon_after_the_revert_still_counts_and_the_last_conclusion_times_it(tmp_path: Path) -> None:
    """C01 in 8.5's run was detected 11 s after its revert: within the grace, it is the fault's. An incident that
    concluded twice (a later alert from a new service started a second round) is timed by its last conclusion."""
    late = OUT + timedelta(seconds=100)
    state = incident(
        "i1",
        [("e1", "payment-service", late)],
        said=claim("payment-service", "config_error"),
        concluded=OUT + timedelta(seconds=150),
    )
    second = TimelineEntry(at=OUT + timedelta(seconds=300), step="conclude", summary="the second round")
    state = state.model_copy(update={"timeline": [*state.timeline, second]})
    run = cluster(
        tmp_path / "c", [fault("C01", "payment-service", "config_error")], [("e1", "payment-service", late)], [state]
    )
    (g,) = grade_runs([run]).grades
    assert g.outcome == "correct" and g.alert_seconds == (late - IN).total_seconds()
    assert g.seconds_to_conclusion == (OUT + timedelta(seconds=300) - IN).total_seconds()


def test_probes_are_counted_per_incident_across_its_looks() -> None:
    from app.grading import probes_of

    timeline = [TimelineEntry(at=T0, step=step, summary="…") for step in ("probe", "conclude", "probe", "probe")]
    state = IncidentState(incident_id="i", timeline=timeline, probes=2)  # 2: the newest look's own (9.7)
    assert probes_of(state) == 3
