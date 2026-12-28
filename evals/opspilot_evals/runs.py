"""One graded run on disk: what is stored per run, how it is read back, and how it is collected from GitHub.

A stored run is a folder `results/runs/<config>-<run id>/` with:
  meta.json          run id, config ("memory-on" / "memory-off"), kind (KINDS below), commit, date, note
  grades.json        the detector against the static rules, per scenario (ml/anomaly-detector/grade.py)
  agent-grades.json  the agent against the ground truth, per scenario (agent/grade.py)
  hypotheses.json    per scenario, the hypotheses the agent still held after its review (for top-3)
Raw incident files are not stored (hundreds of KB each); only what the metrics read.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIGS = ("memory-on", "memory-off")
# "earlier": benchmark runs of a version from before the benchmark was started again (ADR 0036 addendum 2)
KINDS = ("benchmark", "earlier", "pilot")


@dataclass(frozen=True)
class Run:
    run_id: str
    config: str
    kind: str
    commit: str
    date: str
    note: str
    detector: dict[str, Any]  # grades.json
    agent: dict[str, Any]  # agent-grades.json
    hypotheses: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # scenario -> hypotheses
    incidents_with_429: int = 0  # incidents in which Gemini answered 429 (the free quota ran out): ADR 0036 addendum 1

    @property
    def scenarios(self) -> list[str]:
        return [g["id"] for g in self.agent["grades"]]


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError as e:
        raise ValueError(f"{path}: missing") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{path}: not JSON ({e})") from e


def load_run(folder: Path) -> Run:
    """Read one stored run, checking the shape so a broken file fails here with its name, not later with a KeyError."""
    meta = _read(folder / "meta.json")
    for key in ("run_id", "config", "kind", "commit", "date"):
        if not isinstance(meta.get(key), str) or not meta[key]:
            raise ValueError(f"{folder / 'meta.json'}: needs a text value for {key!r}")
    if meta["config"] not in CONFIGS:
        raise ValueError(f"{folder / 'meta.json'}: config {meta['config']!r} is not one of {CONFIGS}")
    if meta["kind"] not in KINDS:
        raise ValueError(f"{folder / 'meta.json'}: kind {meta['kind']!r} is not one of {KINDS}")
    detector = _read(folder / "grades.json")
    agent = _read(folder / "agent-grades.json")
    if not isinstance(detector.get("grades"), list) or not isinstance(agent.get("grades"), list):
        raise ValueError(f"{folder}: grades.json and agent-grades.json need a 'grades' list")
    if not isinstance(agent.get("summary"), dict):
        raise ValueError(f"{folder / 'agent-grades.json'}: needs a 'summary'")
    hypotheses_path = folder / "hypotheses.json"
    hypotheses = _read(hypotheses_path) if hypotheses_path.exists() else {}
    quota = meta.get("incidents_with_429", 0)
    if not isinstance(quota, int) or isinstance(quota, bool) or quota < 0:
        raise ValueError(f"{folder / 'meta.json'}: incidents_with_429 must be a whole number, 0 or more")
    return Run(
        run_id=meta["run_id"],
        config=meta["config"],
        kind=meta["kind"],
        commit=meta["commit"],
        date=meta["date"],
        note=str(meta.get("note", "")),
        detector=detector,
        agent=agent,
        hypotheses=hypotheses,
        incidents_with_429=quota,
    )


def load_all(results_dir: Path) -> list[Run]:
    """Every stored run under results/runs, oldest first. One run id in two folders is an error (counted twice)."""
    runs = [load_run(p) for p in sorted((results_dir / "runs").glob("*/")) if (p / "meta.json").exists()]
    seen: set[str] = set()
    for run in runs:
        if run.run_id in seen:
            raise ValueError(f"run {run.run_id} is stored twice")
        seen.add(run.run_id)
    return sorted(runs, key=lambda r: (r.date, r.run_id))


def hypotheses_from_incidents(agent_grades: dict[str, Any], incidents: dict[str, dict[str, Any]]) -> dict[str, list]:
    """Per scenario, the (service, category, confidence) the agent still held after its review, best first.

    `incidents` maps an incident id to its final state (the incidents.jsonl of the run's artifacts). The scenario's
    incident is the one the grader picked (agent-grades.json -> grades[].incident).
    """
    out: dict[str, list] = {}
    for grade in agent_grades["grades"]:
        incident = incidents.get(grade.get("incident") or "")
        if not incident:
            continue
        out[grade["id"]] = [
            {"service": h.get("root_service"), "category": h.get("category"), "confidence": h.get("confidence")}
            for h in (incident.get("hypotheses") or [])
        ]
    return out


def incidents_with_429(incidents: dict[str, dict[str, Any]]) -> int:
    """How many incidents had the model refuse for quota: its timeline says "Gemini answered 429"."""
    return sum("Gemini answered 429" in json.dumps(i.get("timeline") or []) for i in incidents.values())


def read_incidents(artifact_dirs: list[Path]) -> dict[str, dict[str, Any]]:
    """Every incident in the `chaos-results-*` artifacts of a run, by id (each cluster's agent/incidents.jsonl)."""
    found: dict[str, dict[str, Any]] = {}
    for folder in artifact_dirs:
        path = folder / "agent" / "incidents.jsonl"
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            try:
                incident = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(incident, dict) and incident.get("incident_id"):
                found[str(incident["incident_id"])] = incident
    return found
