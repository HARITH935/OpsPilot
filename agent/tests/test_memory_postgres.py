"""The memory on a real Postgres with pgvector (CI: AGENT_TEST_POSTGRES=1, the pgvector image as the service, PG* set):
the tables, the `vector(768)` column, the `<=>` search and the upserts. Same rules as test_memory.py on LocalVectors,
the fake embedder so that no model is needed."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import make_alert

from app.embedding import FakeEmbedder
from app.memory import Memory, PgVectors, chunks_of, item_of
from app.pool import open_pool
from app.state import Hypothesis, IncidentState, RemediationPlan

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(os.environ.get("AGENT_TEST_POSTGRES") != "1", reason="no test database"),
]

RUNBOOKS = Path(__file__).parents[2] / "docs" / "runbooks"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def pool() -> Iterator[Any]:
    pool = open_pool()
    with pool.connection() as conn:
        conn.execute("DROP TABLE IF EXISTS agent_incident_memory, agent_runbook_chunks")
    yield pool
    pool.close()


def finished(
    incident_id: str, service: str, features: tuple[str, ...], outcome_recovered: bool = True
) -> IncidentState:
    return IncidentState(
        incident_id=incident_id,
        alerts=[make_alert(f"e-{incident_id}", service, features)],
        root_cause=Hypothesis(
            id="h1",
            statement=f"trouble in {service}",
            root_service=service,
            category="faulty_release",
            confidence=0.9,
            supporting=["metrics:1"],
            contradicting=[],
        ),
        plan=RemediationPlan(action="ROLLBACK_DEPLOYMENT", target=service, params={}, risk="medium", rationale="why"),
        approval="approved",
        executed_at=NOW,
        recovered=outcome_recovered,
    )


def test_the_tables_are_set_up_twice_without_harm(pool: Any) -> None:
    memory = Memory(FakeEmbedder(), PgVectors(pool))
    memory.setup()
    memory.setup()  # a restarted pod does it again


def test_an_incident_is_stored_found_by_meaning_and_replaced_not_duplicated(pool: Any) -> None:
    memory = Memory(FakeEmbedder(), PgVectors(pool))
    memory.setup()
    memory.remember(finished("a", "order-service", ("error_rate", "restarts")), NOW)
    memory.remember(finished("b", "inventory-service", ("consumer_lag",)), NOW)
    hits = memory.similar_incidents("inventory-service alarmed on consumer_lag", k=2)
    assert [h.item.incident_id for h in hits] == ["b", "a"]
    assert hits[0].distance < hits[1].distance
    assert hits[0].item == item_of(finished("b", "inventory-service", ("consumer_lag",)), NOW)  # the row, whole
    memory.remember(finished("b", "inventory-service", ("consumer_lag",), outcome_recovered=False), NOW)
    again = memory.similar_incidents("inventory-service", k=5)
    assert sorted((h.item.incident_id, h.item.outcome) for h in again) == [("a", "recovered"), ("b", "not_recovered")]


@pytest.mark.skipif(not RUNBOOKS.is_dir(), reason="the runbooks are not beside the agent")
def test_the_runbooks_are_indexed_once_and_searched(pool: Any) -> None:
    memory = Memory(FakeEmbedder(), PgVectors(pool))
    memory.setup()
    chunks = chunks_of(RUNBOOKS)
    assert memory.index_runbooks(chunks) == len(chunks)
    assert memory.index_runbooks(chunks) == 0  # a pod restart embeds nothing again
    top = memory.runbook_sections("pod in CrashLoopBackOff, rollout does not finish", k=3)
    assert len(top) == 3 and "C01" in [h.chunk.runbook for h in top]
