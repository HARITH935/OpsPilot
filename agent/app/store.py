"""Which incident does an alert belong to? (triage's de-duplication, Part B §B5.2)

Two small tables in the agent's database, next to LangGraph's checkpoint tables:
- agent_incidents: each incident's first and latest alert time, to find the one an alert joins;
- agent_alerts: alert (eventId) → incident, so a redelivered alert lands in the same incident again.

The LangGraph state holds everything else. These tables exist because "find the incident whose alerts span 09:25–09:31"
is a database question, while a checkpoint is one blob per incident that can't be searched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.state import Alert
from app.triage import DEDUP_WINDOW, joins

# One statement per string: the pool prepares every query (prepare_threshold=0, app/pool.py), and Postgres can't
# prepare a string that holds several statements ("cannot insert multiple commands into a prepared statement")
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS agent_incidents (
        incident_id    text PRIMARY KEY,
        first_alert_at timestamptz NOT NULL,
        last_alert_at  timestamptz NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS agent_incidents_last_alert_at ON agent_incidents (last_alert_at)",
    """CREATE TABLE IF NOT EXISTS agent_alerts (
        event_id    text PRIMARY KEY,
        incident_id text NOT NULL REFERENCES agent_incidents,
        received_at timestamptz NOT NULL DEFAULT now()
    )""",
)

ASSIGN_LOCK = 9_100_001  # any fixed number: one assignment at a time, even with two agent pods


class Store(Protocol):
    def setup(self) -> None: ...

    def assign(self, alert: Alert) -> tuple[str, bool]:
        """The incident this alert belongs to, and whether it was just created for it."""
        ...

    def ping(self) -> None:
        """Raises if the database can't be reached (readiness)."""
        ...


class PostgresStore:
    def __init__(self, pool: object) -> None:
        self._pool = pool  # a psycopg_pool.ConnectionPool, shared with the checkpointer

    def setup(self) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            for statement in SCHEMA:
                conn.execute(statement)

    def ping(self) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute("SELECT 1")

    def assign(self, alert: Alert) -> tuple[str, bool]:
        at = alert.occurred_at
        with self._pool.connection() as conn, conn.transaction():  # type: ignore[attr-defined]
            # Held until the transaction ends: two alerts of the same moment can't both open a new incident
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ASSIGN_LOCK,))
            row = conn.execute("SELECT incident_id FROM agent_alerts WHERE event_id = %s", (alert.event_id,)).fetchone()
            if row:  # seen before (Kafka redelivered it): the same incident as the first time
                return _first(row), False
            row = conn.execute(
                """SELECT incident_id FROM agent_incidents
                   WHERE first_alert_at - %(window)s <= %(at)s AND %(at)s <= last_alert_at + %(window)s
                   ORDER BY last_alert_at DESC LIMIT 1""",
                {"at": at, "window": DEDUP_WINDOW},
            ).fetchone()
            if row:
                incident_id, created = _first(row), False
                conn.execute(
                    """UPDATE agent_incidents SET first_alert_at = least(first_alert_at, %(at)s),
                       last_alert_at = greatest(last_alert_at, %(at)s) WHERE incident_id = %(id)s""",
                    {"at": at, "id": incident_id},
                )
            else:
                incident_id, created = alert.payload.incident_id, True
                conn.execute(
                    """INSERT INTO agent_incidents (incident_id, first_alert_at, last_alert_at)
                       VALUES (%(id)s, %(at)s, %(at)s)""",
                    {"id": incident_id, "at": at},
                )
            conn.execute(
                "INSERT INTO agent_alerts (event_id, incident_id) VALUES (%s, %s)", (alert.event_id, incident_id)
            )
            return incident_id, created


def _first(row: object) -> str:
    # The pool's connections return rows as dicts (the checkpointer needs that); plain tuples work too
    return str(row["incident_id"] if isinstance(row, dict) else row[0])  # type: ignore[index]


@dataclass
class MemoryStore:
    """The same rules in memory: for tests, and the laptop without a database."""

    incidents: dict[str, tuple[datetime, datetime]] = field(default_factory=dict)  # id → first, last alert
    alerts: dict[str, str] = field(default_factory=dict)  # eventId → incident id

    def setup(self) -> None:
        pass

    def ping(self) -> None:
        pass

    def assign(self, alert: Alert) -> tuple[str, bool]:
        if alert.event_id in self.alerts:
            return self.alerts[alert.event_id], False
        at = alert.occurred_at
        near = [(last, iid) for iid, (first, last) in self.incidents.items() if joins(alert, first, last)]
        if near:
            _, incident_id = max(near)
            first, last = self.incidents[incident_id]
            self.incidents[incident_id] = (min(first, at), max(last, at))
            created = False
        else:
            incident_id, created = alert.payload.incident_id, True
            self.incidents[incident_id] = (at, at)
        self.alerts[alert.event_id] = incident_id
        return incident_id, created
