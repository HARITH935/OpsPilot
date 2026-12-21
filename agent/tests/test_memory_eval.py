"""The retrieval check's plumbing (app/memory_eval.py, step 11.2) on a recorded graded run, with the fake embedder: the
inputs parse, every scenario with an incident gets a query and a row, the numbers add up. How good the REAL model's
search is isn't tested here (that is a measurement, written into docs and ADR 0034's addendum), only that it is counted
right."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.embedding import FakeEmbedder
from app.memory import LocalVectors, Memory, chunks_of
from app.memory_eval import EvalError, Row, cases_of, evaluate, summary, table

RUN = Path(__file__).parents[1] / "results" / "chaos-2026-12-18"
RUNBOOKS = Path(__file__).parents[2] / "docs" / "runbooks"
pytestmark = pytest.mark.skipif(not RUN.is_dir() or not RUNBOOKS.is_dir(), reason="no recorded run beside the agent")


def test_every_graded_scenario_with_an_incident_becomes_a_case() -> None:
    cases = cases_of(RUN)
    assert {c.scenario for c in cases} >= {"C01", "C05", "C10"} and len(cases) >= 10
    assert all(c.query and c.incident for c in cases)


def test_each_case_gets_a_row_and_the_rank_is_where_the_scenarios_own_runbook_stands() -> None:
    memory = Memory(FakeEmbedder(), LocalVectors())
    memory.index_runbooks(chunks_of(RUNBOOKS))
    cases = cases_of(RUN)
    rows = evaluate(memory, cases)
    assert [r.scenario for r in rows] == [c.scenario for c in cases]
    for r in rows:
        assert len(r.found) == len(r.distances) == 12
        assert (r.rank is None) == (r.scenario not in r.found)
        if r.rank:
            assert r.found[r.rank - 1] == r.scenario and r.scenario not in r.found[: r.rank - 1]


def test_the_summary_counts_top_one_and_top_three() -> None:
    rows = [
        Row("C01", ["C01", "C02"], [0.1, 0.2], 1),
        Row("C02", ["C05", "C03", "C02"], [0.2, 0.3, 0.4], 3),
        Row("C03", ["C05", "C06"], [0.3, 0.5], None),
        Row("C04", ["C05", "C04"], [0.3, 0.5], 2),
    ]
    s = summary(rows)
    assert (s["queries"], s["top1"], s["top3"]) == (4, 0.25, 0.75)
    assert "4 queries: top-1 25%, top-3 75%" in table("x", rows)


def test_a_folder_that_is_not_a_graded_run_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(EvalError):
        cases_of(tmp_path)
