"""Grading (8.5, ADR 0023): what counts as detected, how fast, on the right service, and a false alarm before."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import grade as grade_command
from opspilot_detector.grading import (
    BEFORE,
    GRACE,
    STEP,
    Fault,
    GradingError,
    detect,
    grade,
    grade_runs,
    model_alarms,
    rule_alarms,
    table,
)

SERVICES = ["api-gateway", "order-service", "inventory-service", "payment-service"]
T0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)  # the fault goes in
REVERTED = T0 + timedelta(minutes=8)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def fault(id_: str = "C12", root: str = "payment-service", injected: datetime | None = T0, **more: object) -> Fault:
    return Fault(id=id_, root_service=root, passed=True, injected_at=injected, reverted_at=REVERTED, **more)


def event(when: datetime, service: str = "payment-service") -> str:
    """One line of incidents.jsonl, as serving publishes it (B2.1 envelope, camelCase)."""
    return json.dumps(
        {
            "eventId": "e",
            "eventType": "AnomalyDetected",
            "aggregateId": "i",
            "occurredAt": when.isoformat().replace("+00:00", "Z"),
            "traceId": None,
            "version": 1,
            "payload": {"incidentId": "i", "service": service, "score": 0.1, "threshold": 0.01, "topSignals": []},
        }
    )


def firing(name: str, start: datetime, steps: int, job: str | None = None) -> dict:
    """One ALERTS series of a query_range answer: a point every STEP s while it fires."""
    metric = {"__name__": "ALERTS", "alertname": name, "alertstate": "firing"} | ({"job": job} if job else {})
    first = start.timestamp()
    return {"metric": metric, "values": [[first + i * STEP, "1"] for i in range(steps)]}


def answer(*series: dict) -> dict:
    return {"status": "success", "data": {"resultType": "matrix", "result": list(series)}}


def test_detected_with_its_time_and_the_right_service() -> None:
    found = detect(fault(), model_alarms([event(at(47))]), SERVICES)
    assert found.detected and found.seconds == 47 and found.by == "payment-service"
    assert found.right_service is True and not found.noisy_before
    wrong = detect(fault(), model_alarms([event(at(30), "order-service"), event(at(47))]), SERVICES)
    assert wrong.by == "order-service" and wrong.right_service is False  # the FIRST alarm is judged


def test_the_grace_after_the_revert_is_the_edge() -> None:
    edge = REVERTED + timedelta(seconds=GRACE)
    assert detect(fault(), model_alarms([event(edge)]), SERVICES).detected
    assert not detect(fault(), model_alarms([event(edge + timedelta(seconds=1))]), SERVICES).detected


def test_an_alarm_before_the_fault_is_a_false_alarm_not_a_detection() -> None:
    before = detect(fault(), model_alarms([event(at(-240))]), SERVICES)
    assert before.noisy_before and not before.detected
    long_before = detect(fault(), model_alarms([event(at(-BEFORE - 1))]), SERVICES)
    assert not long_before.noisy_before  # outside the 5 min: an earlier scenario's business
    both = detect(fault(), model_alarms([event(at(-60)), event(at(90))]), SERVICES)
    assert both.detected and both.noisy_before  # detected, but the false alarm is still counted


def test_a_rule_alarms_where_its_firing_starts() -> None:
    saga_with_a_gap = firing("SagaSlowerThanSLO", at(400), 4)
    saga_with_a_gap["values"] += firing("SagaSlowerThanSLO", at(400 + 6 * STEP), 2)["values"]
    alarms = rule_alarms(
        answer(
            firing("ErrorRateAboveSLO", at(360), 9, job="payment-service"),
            saga_with_a_gap,  # one series, as Prometheus returns it: fires, stops for 2 steps, fires again
            firing("Watchdog", at(10), 50),  # not one of the three SLO rules
        )
    )
    assert [(round((a.at - T0).total_seconds()), a.by) for a in alarms] == [
        (360, "ErrorRateAboveSLO (payment-service)"),
        (400, "SagaSlowerThanSLO"),
        (490, "SagaSlowerThanSLO"),
    ]
    found = detect(fault(), alarms, SERVICES)
    assert found.seconds == 360 and found.right_service is True
    one_series = rule_alarms(
        answer({"metric": {"alertname": "SagaSlowerThanSLO"}, "values": [[1.0, "1"], [16.0, "1"]]})
    )
    assert len(one_series) == 1  # consecutive points are one firing


def test_a_fault_that_never_went_in_is_not_graded() -> None:
    report = grade([fault(injected=None), fault("C11")], model_alarms([event(at(20))]), [], SERVICES)
    assert [g.graded for g in report.grades] == [True, False]  # C11 first: sorted by id
    assert report.model.graded == 1 and report.model.detected == 1
    assert "| C12 | payment-service | ✓ | not run |" in table(report)


def test_a_root_cause_outside_the_four_services_has_no_right_or_wrong() -> None:
    found = detect(fault(root="redis"), model_alarms([event(at(50), "inventory-service")]), SERVICES)
    assert found.detected and found.right_service is None
    report = grade([fault(root="redis")], model_alarms([event(at(50))]), [], SERVICES)
    assert report.model.right_service == 0 and report.model.root_is_a_service == 0


def write_run(folder: Path, faults: list[Fault], events: list[str], alerts: dict) -> Path:
    (folder / "detector").mkdir(parents=True)
    for f in faults:
        (folder / f"{f.id}.json").write_text(f.model_dump_json() + "\n")
    (folder / "detector" / "incidents.jsonl").write_text("\n".join(events) + "\n")
    (folder / "detector" / "alerts.json").write_text(json.dumps(alerts))
    return folder


def test_each_cluster_is_graded_by_its_own_alarms_only(tmp_path: Path) -> None:
    # Two clusters, their faults at the same moment: cluster b's alarm must not count for cluster a's fault
    a = write_run(tmp_path / "a", [fault("C01")], [], answer())
    b = write_run(
        tmp_path / "b", [fault("C04", root="inventory-service")], [event(at(40), "inventory-service")], answer()
    )
    report = grade_runs([a, b], SERVICES)
    assert [(g.id, g.model.detected) for g in report.grades] == [("C01", False), ("C04", True)]
    assert report.model.detected == 1 and report.model.median_seconds == 40


def test_runs_that_cannot_be_graded_are_refused(tmp_path: Path) -> None:
    with pytest.raises(GradingError, match="no chaos results"):
        grade_runs([tmp_path], SERVICES)
    run = write_run(tmp_path / "r", [fault("C01")], [], answer())
    (run / "detector" / "alerts.json").unlink()
    with pytest.raises(GradingError, match="alerts.json is missing"):
        grade_runs([run], SERVICES)
    with pytest.raises(GradingError, match="line 2"):
        model_alarms([event(at(1)), "Processed a total of 1 messages"])
    with pytest.raises(GradingError, match="not a Prometheus range answer"):
        rule_alarms({"status": "error"})
    one, two = (
        write_run(tmp_path / "1", [fault("C01")], [], answer()),
        write_run(tmp_path / "2", [fault("C01")], [], answer()),
    )
    with pytest.raises(GradingError, match="C01 graded twice"):
        grade_runs([one, two], SERVICES)


def test_the_command_writes_the_grades_and_the_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = write_run(
        tmp_path / "run",
        [fault("C01"), fault("C02", root="inventory-service")],
        [event(at(47)), event(at(-60), "api-gateway")],
        answer(firing("LatencyP95AboveSLO", at(330), 5, job="inventory-service")),
    )
    assert grade_command.main(["--run", str(run), "--out", str(tmp_path / "out")]) == 0
    saved = json.loads((tmp_path / "out" / "grades.json").read_text())
    assert saved["model"]["detected"] == 2 and saved["model"]["noisy_before"] == 2  # both faults at T0, one early alarm
    assert saved["rules"]["detected"] == 2 and saved["rules"]["right_service"] == 1
    text = (tmp_path / "out" / "grades.md").read_text()
    assert "**Model (LSTM autoencoders): 2 of 2 detected** (target ≥ 10: missed)" in text
    assert "| C01 | payment-service | ✓ | ✓ (alarm before) | 47 s | payment-service ✓ |" in text
    assert text in capsys.readouterr().out + "\n"
    assert grade_command.main(["--run", str(tmp_path / "nothing"), "--out", str(tmp_path / "x")]) == 1
