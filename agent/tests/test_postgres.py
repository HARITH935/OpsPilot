"""The real database path (CI: AGENT_TEST_POSTGRES=1, Postgres 16 as a service container, PG* set): the Postgres
store and LangGraph's Postgres checkpointer together, and an incident that outlives the process that made it."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from test_consumer import FakePublisher, graded_lines, in_time_order, message

from app.consumer import Handler
from app.graph import build_graph, current, serializer
from app.store import PostgresStore

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(os.environ.get("AGENT_TEST_POSTGRES") != "1", reason="no test database"),
]


def open_pool() -> Any:
    import psycopg_pool
    from psycopg.rows import dict_row

    # the same settings as app.main.build_parts
    return psycopg_pool.ConnectionPool(
        "",
        min_size=1,
        max_size=4,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )


def start(pool: Any) -> Handler:
    """What a pod does at start: its tables (both setups are idempotent), the graph, the handler."""
    from langgraph.checkpoint.postgres import PostgresSaver

    checkpointer = PostgresSaver(pool, serde=serializer())
    checkpointer.setup()
    store = PostgresStore(pool)
    store.setup()
    return Handler(store=store, graph=build_graph(checkpointer), publisher=FakePublisher())


@pytest.fixture
def clean() -> Iterator[None]:
    pool = open_pool()
    with pool.connection() as conn:
        conn.execute(
            "DROP TABLE IF EXISTS agent_alerts, agent_incidents, checkpoints, checkpoint_blobs, checkpoint_writes, "
            "checkpoint_migrations"
        )
    pool.close()
    yield


def test_an_incident_survives_a_restart(clean: None) -> None:
    pool = open_pool()
    handler = start(pool)
    assert handler.handle(message("e1", "order-service", ("cpu_cores",))) == "new_incident"
    assert handler.handle(message("e2", "api-gateway", ("breakers_open",), seconds=20)) == "joined"
    pool.close()  # the pod is gone

    pool = open_pool()  # a new pod: nothing in memory
    handler = start(pool)
    state = current(handler.graph, "det-e1")
    assert [a.event_id for a in state.alerts] == ["e1", "e2"]
    assert state.severity == "SEV1"
    assert state.affected_services == ["order-service", "api-gateway"]
    assert [e.step for e in state.timeline] == ["triage", "triage"]
    # and it keeps working where the old one stopped: a redelivery is recognised, a new alert joins
    assert handler.handle(message("e2", "api-gateway", ("breakers_open",), seconds=20)) == "duplicate"
    assert handler.handle(message("e3", "payment-service", ("restarts",), seconds=40)) == "joined"
    assert current(handler.graph, "det-e1").affected_services == ["order-service", "api-gateway", "payment-service"]
    pool.close()


def test_the_graded_run_in_postgres_matches_memory(clean: None) -> None:
    pool = open_pool()
    handler = start(pool)
    outcomes = [handler.handle(line) for line in in_time_order(graded_lines("C04-C06"))]
    assert outcomes.count("new_incident") == 4  # as test_consumer's in-memory run
    assert outcomes.count("joined") == 18
    pool.close()
