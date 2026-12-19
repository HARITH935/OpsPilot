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
from app.pool import open_pool
from app.store import PostgresStore

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(os.environ.get("AGENT_TEST_POSTGRES") != "1", reason="no test database"),
]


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


def test_an_old_database_gets_the_summary_columns_and_old_incidents_are_listed(clean: None) -> None:
    """A pod of the version before 12.2 made `agent_incidents` without the summary columns: starting the new one adds
    them in place (ALTER ... IF NOT EXISTS), the old incident is listed with the defaults, and a redelivery fills it."""
    from app.store import IncidentFilter

    pool = open_pool()
    with pool.connection() as conn:
        conn.execute(
            "CREATE TABLE agent_alerts (event_id text PRIMARY KEY, incident_id text NOT NULL, "
            "received_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.execute(
            "CREATE TABLE agent_incidents (incident_id text PRIMARY KEY, first_alert_at timestamptz NOT NULL, "
            "last_alert_at timestamptz NOT NULL)"
        )
        conn.execute("INSERT INTO agent_incidents VALUES ('det-old', '2026-12-14T09:00:00Z', '2026-12-14T09:01:00Z')")
    handler = start(pool)  # the upgrade: setup() runs its ALTERs, twice over (every pod start does)
    [row] = handler.store.list_incidents(IncidentFilter(), 10, None)
    assert (row.incident_id, row.status, row.severity, row.services) == ("det-old", "open", None, [])
    pool.close()


def test_a_plan_waiting_for_approval_survives_a_restart_and_can_be_answered(clean: None) -> None:
    """10.2: the question is in the checkpoint, not in the pod: a restart between the plan and the admin's answer
    must not lose it (the saved state, an interrupt included, must come back through our serializer's allow-list)."""
    from app.graph import config, waiting_for_approval
    from app.investigation import Context
    from app.remediation import plan_id
    from app.state import Hypothesis

    pool = open_pool()
    handler = start(pool)
    assert handler.handle(message("e1", "payment-service", ("error_share_5xx",))) == "new_incident"
    root = Hypothesis(
        id="h1",
        statement="a bad release",
        root_service="payment-service",
        category="faulty_release",
        confidence=0.9,
        supporting=["metrics:1"],
        contradicting=[],
    )
    handler.graph.update_state(config("det-e1"), {"status": "diagnosed", "root_cause": root}, as_node="conclude")
    handler.graph.invoke(None, config("det-e1"), context=Context())
    assert waiting_for_approval(handler.graph, "det-e1")
    pool.close()  # the pod is gone

    pool = open_pool()
    handler = start(pool)
    state = current(handler.graph, "det-e1")
    assert state.plan is not None and state.approval == "pending" and waiting_for_approval(handler.graph, "det-e1")
    done = handler.decide("det-e1", "approved", plan_id(state.plan), "github:alice")
    assert done.approval == "approved" and not waiting_for_approval(handler.graph, "det-e1")
    assert done.timeline[-1].summary == "approved by github:alice: ROLLBACK_DEPLOYMENT payment-service"
    pool.close()
