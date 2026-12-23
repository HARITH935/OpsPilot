"""Small made-up runs for the tests; the real pilot runs are tested in test_pilot.py."""

import json
from pathlib import Path

import pytest


def make_run(
    root: Path,
    run_id: str,
    config: str = "memory-on",
    kind: str = "benchmark",
    commit: str = "abc1234",
    correct: tuple[str, ...] = ("C01",),
    detected: tuple[str, ...] = ("C01", "C02"),
    rules: tuple[str, ...] = ("C01",),
    scenarios: tuple[str, ...] = ("C01", "C02", "C03"),
    tokens: int = 3000,
    date: str = "2026-12-24",
    lab_failed: tuple[str, ...] = (),
    incidents_with_429: int = 0,
) -> Path:
    folder = root / "runs" / f"{config}-{run_id}"
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "config": config,
                "kind": kind,
                "commit": commit,
                "date": date,
                "note": "",
                "incidents_with_429": incidents_with_429,
            }
        )
    )
    agent_grades = []
    for i, sid in enumerate(scenarios):
        ok = sid in correct
        agent_grades.append(
            {
                "id": sid,
                "root_service": f"svc-{sid}",
                "category": "config_error",
                "graded": True,
                "lab_passed": sid not in lab_failed,
                "outcome": "correct" if ok else "wrong",
                "right_service": ok,
                "status": "diagnosed",
                "incident": f"inc-{sid}",
                "seconds_to_conclusion": 100.0 + i,
                "tokens": 1000,
            }
        )
    (folder / "agent-grades.json").write_text(
        json.dumps(
            {
                "grades": agent_grades,
                "incidents": [],
                "summary": {
                    "graded": len(scenarios),
                    "correct": len(correct),
                    "incidents": len(scenarios),
                    "false_alarm_incidents": 1,
                    "tokens": tokens,
                    "model_calls": 10,
                    "citations": 20,
                    "citations_found": 20,
                },
            }
        )
    )
    (folder / "grades.json").write_text(
        json.dumps(
            {
                "grades": [
                    {
                        "id": sid,
                        "graded": True,
                        "lab_passed": sid not in lab_failed,
                        "model": {"detected": sid in detected, "seconds": 70.0, "right_service": sid in detected},
                        "rules": {"detected": sid in rules, "seconds": 300.0, "right_service": sid in rules},
                    }
                    for sid in scenarios
                ]
            }
        )
    )
    return folder


@pytest.fixture
def results(tmp_path: Path) -> Path:
    return tmp_path
