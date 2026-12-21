"""Does the runbook search find the right runbook? (11.2, ADR 0034 decision 10a: free and offline.)

For each of the chaos scenarios in a graded run (results/chaos-*/), take the incident the agent opened for it, build the
query `recall_memory` would build from the evidence the specialists had collected (app/memory.py `query_of`, a rule
fixed before the first measurement), search the 12 runbooks and ask: is the scenario's own runbook (C05 for C05) the
first section found (top-1), or among the first three (top-3, what the model is shown)? Nothing here asks a model to
reason and nothing is spent: the recorded evidence is replayed through the search.

Limits, said plainly: 12 scenarios is a small test; a runbook for failure C05 may rightly be near C10's trouble (both
are "a bad release"), so a miss is not always a mistake; and the evidence is what the agent collected, which had its own
problems (Phase 9). The ground truth is the scenario's id only; the runbooks never mention how the lab causes a fault
(docs/runbooks/README.md), so the search can't read the answer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.memory import Memory, query_of
from app.state import IncidentState

SEARCH_DEPTH = 12  # sections searched to find the rank of the right runbook


class EvalError(Exception):
    """The input isn't a graded run, or can't be read."""


@dataclass(frozen=True)
class Case:
    scenario: str
    incident: str
    query: str


@dataclass(frozen=True)
class Row:
    scenario: str
    found: list[str]  # runbook ids of the sections found, nearest first (a runbook may repeat)
    distances: list[float]
    rank: int | None  # 1-based position of the scenario's own runbook among the sections, None: not in the first 12


def cases_of(run: Path) -> list[Case]:
    """One case per graded scenario that has an incident: a graded run's folder (cluster folders + grades/)."""
    grades_file = run / "grades" / "agent-grades.json"
    try:
        grades = json.loads(grades_file.read_text(encoding="utf-8"))["grades"]
    except (OSError, KeyError, json.JSONDecodeError) as e:
        raise EvalError(f"{grades_file}: {e}") from e
    states: dict[str, IncidentState] = {}
    for file in sorted(run.glob("*/agent/incidents.jsonl")):
        for line in file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                state = IncidentState.model_validate_json(line)
                states[state.incident_id] = state
    cases = []
    for row in grades:
        state = states.get(row.get("incident") or "")
        if state is not None and state.evidence:
            cases.append(Case(row["id"], state.incident_id, query_of(state)))
    if not cases:
        raise EvalError(f"{run}: no graded scenario with an incident and evidence")
    return cases


def evaluate(memory: Memory, cases: list[Case]) -> list[Row]:
    rows = []
    for case in cases:
        hits = memory.runbook_sections(case.query, SEARCH_DEPTH)
        found = [h.chunk.runbook for h in hits]
        rank = found.index(case.scenario) + 1 if case.scenario in found else None
        rows.append(Row(case.scenario, found, [round(h.distance, 3) for h in hits], rank))
    return rows


def summary(rows: list[Row]) -> dict[str, float]:
    n = len(rows)
    return {
        "queries": n,
        "top1": sum(1 for r in rows if r.rank == 1) / n,
        "top3": sum(1 for r in rows if r.rank is not None and r.rank <= 3) / n,
        "nearest_right": min((r.distances[r.rank - 1] for r in rows if r.rank), default=float("nan")),
        "nearest_wrong_top1": min((r.distances[0] for r in rows if r.rank != 1), default=float("nan")),
    }


def table(label: str, rows: list[Row]) -> str:
    out = [
        f"### {label}",
        "",
        "| scenario | rank of its own runbook | first three found | nearest distance |",
        "|---|---|---|---|",
    ]
    for r in rows:
        rank = str(r.rank) if r.rank else "not in the first 12"
        out.append(f"| {r.scenario} | {rank} | {', '.join(r.found[:3])} | {r.distances[0] if r.distances else '-'} |")
    s = summary(rows)
    out += [
        "",
        f"**{s['queries']:.0f} queries: top-1 {s['top1']:.0%}, top-3 {s['top3']:.0%}** "
        f"(the first three sections are what the model is shown).",
    ]
    return "\n".join(out)
