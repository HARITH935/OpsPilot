"""The de-duplication rules, against both stores: in memory (always) and Postgres (with AGENT_TEST_POSTGRES=1 and
the PG* variables set: CI's python-agent job, Postgres as a service container)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta

import pytest
from conftest import make_alert

from app.store import MemoryStore, PostgresStore, Store

POSTGRES = os.environ.get("AGENT_TEST_POSTGRES") == "1"


def postgres_pool() -> object:
    import psycopg_pool
    from psycopg.rows import dict_row

    return psycopg_pool.ConnectionPool(
        "", min_size=1, max_size=2, kwargs={"autocommit": True, "row_factory": dict_row}, open=True
    )


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.postgres)])
def store(request: pytest.FixtureRequest) -> Iterator[Store]:
    if request.param == "memory":
        yield MemoryStore()
        return
    if not POSTGRES:
        pytest.skip("no test database (set AGENT_TEST_POSTGRES=1 and PG*)")
    pool = postgres_pool()
    with pool.connection() as conn:  # type: ignore[attr-defined]
        conn.execute("DROP TABLE IF EXISTS agent_alerts, agent_incidents")
    s = PostgresStore(pool)
    s.setup()
    s.setup()  # twice: setup must be safe to repeat (every pod start runs it)
    yield s
    pool.close()  # type: ignore[attr-defined]


def test_the_first_alert_opens_an_incident_named_after_it(store: Store) -> None:
    assert store.assign(make_alert("e1")) == ("det-e1", True)


def test_an_alert_within_five_minutes_joins_from_any_service(store: Store) -> None:
    store.assign(make_alert("e1", "order-service"))
    assert store.assign(make_alert("e2", "api-gateway", at=timedelta(minutes=4))) == ("det-e1", False)
    # the span grew to 4 min: 8 min after the start is still within 5 min of its latest alert
    assert store.assign(make_alert("e3", "payment-service", at=timedelta(minutes=8))) == ("det-e1", False)


def test_an_alert_later_than_that_opens_a_new_incident(store: Store) -> None:
    store.assign(make_alert("e1"))
    assert store.assign(make_alert("e2", at=timedelta(minutes=5, seconds=1))) == ("det-e2", True)


def test_a_redelivered_alert_goes_to_the_same_incident_and_is_not_new(store: Store) -> None:
    store.assign(make_alert("e1"))
    store.assign(make_alert("e2", at=timedelta(minutes=20)))  # another incident meanwhile
    assert store.assign(make_alert("e1")) == ("det-e1", False)


def test_a_late_delivery_of_an_earlier_alarm_joins_and_widens_the_span(store: Store) -> None:
    store.assign(make_alert("e1", at=timedelta(minutes=10)))
    assert store.assign(make_alert("e0", at=timedelta(minutes=6))) == ("det-e1", False)
    # the span now starts at 6 min: an alert at 2 min is within 5 min of it
    assert store.assign(make_alert("e-1", at=timedelta(minutes=2))) == ("det-e1", False)


def test_with_two_incidents_in_reach_the_most_recent_one_wins(store: Store) -> None:
    store.assign(make_alert("a", at=timedelta(minutes=0)))
    store.assign(make_alert("b", at=timedelta(minutes=8)))  # 8 min later: its own incident
    # 4 min: within 5 min of both; it joins the one whose latest alert is more recent
    assert store.assign(make_alert("c", at=timedelta(minutes=4))) == ("det-b", False)
