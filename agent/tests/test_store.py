"""The de-duplication rules, against both stores: in memory (always) and Postgres (with AGENT_TEST_POSTGRES=1 and
the PG* variables set: CI's python-agent job, Postgres as a service container)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta

import pytest
from conftest import T0, make_alert

from app.state import Hypothesis, IncidentState, RemediationPlan
from app.store import Cursor, IncidentFilter, MemoryStore, PostgresStore, Store

POSTGRES = os.environ.get("AGENT_TEST_POSTGRES") == "1"


def postgres_pool() -> object:
    from app.pool import open_pool

    return open_pool(max_size=2)  # the app's own settings (app/pool.py)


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


# ── An incident whose looks are used up (ADR 0046) ───────────────────────────────────────────────────────────────────
def called(category: str) -> Hypothesis:
    return Hypothesis(
        id="h1",
        statement="s",
        root_service="order-service",
        category=category,
        confidence=0.9,
        supporting=[],
        contradicting=[],
    )


def healed_three_times(store: Store, incident_id: str, minutes: int, **changes: object) -> None:
    """Records an incident whose third and last look, at this minute, said "healed by itself": nothing to do."""
    state = IncidentState(
        incident_id=incident_id,
        status="diagnosed",
        root_cause=called("transient"),
        looks=3,
        look_at=T0 + timedelta(minutes=minutes),
        concluded=["look 1", "look 2", "look 3"],
        plan=RemediationPlan(action="NO_ACTION", target="order-service", params={}, risk="low", rationale="r"),
    )
    store.record(state.model_copy(update=changes), T0 + timedelta(minutes=minutes, seconds=20))


def test_an_alarm_after_the_looks_are_used_up_opens_a_new_incident(store: Store) -> None:
    """C08 on 2026-12-29: false alarms had used the three looks, the fault alarmed 1.6 min later, and nobody looked."""
    store.assign(make_alert("e1"))
    store.assign(make_alert("e2", at=timedelta(minutes=4)))
    healed_three_times(store, "det-e1", minutes=8)
    # Another service's alarm about the moment that look examined is part of what it judged
    assert store.assign(make_alert("same", "payment-service", at=timedelta(minutes=8))) == ("det-e1", False)
    assert store.assign(make_alert("fault", at=timedelta(minutes=8, seconds=15))) == ("det-fault", True)
    assert store.assign(make_alert("next", "api-gateway", at=timedelta(minutes=10))) == ("det-fault", False)
    assert store.assign(make_alert("fault", at=timedelta(minutes=8, seconds=15))) == ("det-fault", False)  # redelivered
    old = store.get_summary("det-e1")
    assert old is not None and old.last_alert_at == T0 + timedelta(minutes=8)  # the new alarms aren't counted there


def test_only_one_new_incident_in_a_row(store: Store) -> None:
    """Endless false alarms must not open incident after incident: each may cost three looks of the free quota."""
    store.assign(make_alert("e1"))
    healed_three_times(store, "det-e1", minutes=4)
    assert store.assign(make_alert("e2", at=timedelta(minutes=5))) == ("det-e2", True)
    healed_three_times(store, "det-e2", minutes=9)
    assert store.assign(make_alert("e3", at=timedelta(minutes=10))) == ("det-e2", False)
    # Five quiet minutes later it is new trouble, as always, and that incident starts afresh
    assert store.assign(make_alert("e4", at=timedelta(minutes=16))) == ("det-e4", True)
    healed_three_times(store, "det-e4", minutes=20)
    assert store.assign(make_alert("e5", at=timedelta(minutes=20, seconds=30))) == ("det-e5", True)


@pytest.mark.parametrize(
    "changes",
    [
        {"looks": 2, "concluded": ["look 1", "look 2"]},  # it can still look itself
        {"looks": 3, "concluded": ["look 1", "look 2"]},  # its last look is not finished
        {"status": "escalated", "root_cause": None},  # a human has it
        {"status": "resolved"},
        {"root_cause": called("code_bug")},
        {  # "healed by itself" said twice about a new revision (ADR 0045): a repair waits, its alarms belong here
            "plan": RemediationPlan(
                action="ROLLBACK_DEPLOYMENT", target="order-service", params={}, risk="high", rationale="r"
            )
        },
    ],
)
def test_any_other_incident_keeps_its_alarms(store: Store, changes: dict[str, object]) -> None:
    store.assign(make_alert("e1"))
    healed_three_times(store, "det-e1", minutes=4, **changes)
    assert store.assign(make_alert("e2", at=timedelta(minutes=5))) == ("det-e1", False)


# ── The read model (12.2): one summary row per incident, for the list and its filters ───────────────────────────────
def opened(store: Store, event_id: str, service: str = "order-service", minutes: int = 0, **changes: object) -> str:
    """An incident opened by one alert, and its summary row recorded from a state (as the handler does)."""
    alert = make_alert(event_id, service, at=timedelta(minutes=minutes))
    incident_id, _ = store.assign(alert)
    state = IncidentState(
        incident_id=incident_id, alerts=[alert], severity="SEV2", status="investigating", affected_services=[service]
    ).model_copy(update=changes)
    store.record(state, T0 + timedelta(minutes=minutes, seconds=10))
    return incident_id


def test_a_recorded_incident_is_listed_with_its_facts(store: Store) -> None:
    opened(store, "e1", "payment-service")
    [row] = store.list_incidents(IncidentFilter(), 10, None)
    assert (row.incident_id, row.status, row.severity, row.services) == (
        "det-e1",
        "investigating",
        "SEV2",
        ["payment-service"],
    )
    assert row.started_at == T0 and row.resolved_at is None and row.mttr_seconds is None
    assert store.get_summary("det-e1") == row
    assert store.get_summary("nope") is None


def test_recording_again_updates_the_row_and_keeps_the_first_alert_time(store: Store) -> None:
    opened(store, "e1")
    later = opened(store, "e2", minutes=3)  # joins det-e1 (within 5 min): the incident's last alert moves
    assert later == "det-e1"
    row = store.get_summary("det-e1")
    assert row is not None and row.started_at == T0 and row.last_alert_at == T0 + timedelta(minutes=3)


def test_the_resolved_time_is_set_once_and_never_moved(store: Store) -> None:
    opened(store, "e1")
    state = IncidentState(incident_id="det-e1", status="resolved", severity="SEV2", affected_services=["order-service"])
    store.record(state, T0 + timedelta(minutes=9))
    store.record(state, T0 + timedelta(minutes=30))  # a redelivery recorded it again
    row = store.get_summary("det-e1")
    assert row is not None and row.resolved_at == T0 + timedelta(minutes=9) and row.mttr_seconds == 540.0


def test_the_list_is_newest_first_and_the_filters_combine(store: Store) -> None:
    opened(store, "e1", "order-service", 0)
    opened(store, "e2", "payment-service", 10, severity="SEV1")
    opened(store, "e3", "order-service", 20, status="resolved")
    ids = lambda f: [r.incident_id for r in store.list_incidents(f, 10, None)]  # noqa: E731
    assert ids(IncidentFilter()) == ["det-e3", "det-e2", "det-e1"]
    assert ids(IncidentFilter(service="order-service")) == ["det-e3", "det-e1"]
    assert ids(IncidentFilter(service="order-service", status="investigating")) == ["det-e1"]
    assert ids(IncidentFilter(severity="SEV1")) == ["det-e2"]
    assert ids(IncidentFilter(since=T0 + timedelta(minutes=5), until=T0 + timedelta(minutes=15))) == ["det-e2"]


def test_one_more_than_asked_comes_back_and_the_cursor_continues_after_the_last_shown(store: Store) -> None:
    for i in range(4):
        opened(store, f"e{i}", minutes=10 * i)
    rows = store.list_incidents(IncidentFilter(), 2, None)
    assert [r.incident_id for r in rows] == ["det-e3", "det-e2", "det-e1"]  # 2 asked, +1 says "there is more"
    after = Cursor(rows[1].started_at, rows[1].incident_id)
    assert [r.incident_id for r in store.list_incidents(IncidentFilter(), 2, after)] == ["det-e1", "det-e0"]


def test_a_cursor_round_trips_and_a_forged_one_is_refused() -> None:
    cursor = Cursor(T0, "det-e1")
    assert Cursor.decode(cursor.encode()) == cursor
    for bad in ("", "!!!", "bm9wZQ==", "Zm9vfA=="):  # not base64 / no "|" / no id
        with pytest.raises(ValueError, match="invalid cursor"):
            Cursor.decode(bad)
