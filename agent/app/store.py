"""Which incident does an alert belong to? (triage's de-duplication, Part B §B5.2)

Two small tables in the agent's database, next to LangGraph's checkpoint tables:
- agent_incidents: each incident's first and latest alert time, to find the one an alert joins;
- agent_alerts: alert (eventId) → incident, so a redelivered alert lands in the same incident again.

An incident that has used its looks and said "healed by itself" doesn't take a later alarm: that one opens a new
incident, which can be looked at (ADR 0046). Once in a row: the new one (`follows`) keeps all its alarms.

The LangGraph state holds everything else. These tables exist because "find the incident whose alerts span 09:25–09:31"
is a database question, while a checkpoint is one blob per incident that can't be searched.

12.2 adds the incident **list** to the same table (ADR 0025): after every step the handler writes a summary of the
incident (status, severity, services, root cause, when it resolved) into agent_incidents, so "the open SEV1s of the last
hour, newest first, 20 at a time" is one indexed query instead of reading every checkpoint. The checkpoint stays the
source of truth for the details (evidence, hypotheses, timeline); the summary is a copy that `record` rewrites.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.investigation import used_up_at
from app.state import Alert, IncidentState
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
    # The list's summary (12.2). ALTER ... IF NOT EXISTS: a pod upgraded from 9.x adds the columns to the table it has,
    # and an incident from before them reads as "open" until its next step rewrites the row (`record`).
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'open'",
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS severity text",
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS services text[] NOT NULL DEFAULT '{}'",
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS root_cause text",
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS resolved_at timestamptz",
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now()",
    # ADR 0046: the moment after which an alarm no longer joins, and the used-up incident this one was opened after
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS used_up_at timestamptz",
    "ALTER TABLE agent_incidents ADD COLUMN IF NOT EXISTS follows text",
    # Newest first, the id breaking ties: the order of the list and of its cursor
    "CREATE INDEX IF NOT EXISTS agent_incidents_listing ON agent_incidents (first_alert_at DESC, incident_id DESC)",
    """CREATE TABLE IF NOT EXISTS agent_alerts (
        event_id    text PRIMARY KEY,
        incident_id text NOT NULL REFERENCES agent_incidents,
        received_at timestamptz NOT NULL DEFAULT now()
    )""",
)

ASSIGN_LOCK = 9_100_001  # any fixed number: one assignment at a time, even with two agent pods


MAX_PAGE = 50  # B5.6: cursor pagination, at most 50 incidents a page


@dataclass(frozen=True)
class IncidentSummary:
    """One row of the incident list: what the list and its filters need, without opening the checkpoint."""

    incident_id: str
    status: str  # open | investigating | diagnosed | escalated | resolved (state.py)
    severity: str | None  # SEV1..SEV3
    services: list[str]  # the services that alarmed, the first one first
    root_cause: str | None  # the winning hypothesis' statement, once there is one
    started_at: datetime  # the first alert
    last_alert_at: datetime
    resolved_at: datetime | None
    updated_at: datetime

    @property
    def mttr_seconds(self) -> float | None:
        """Time to recover: from the first alert to resolved. None while the incident is open."""
        return None if self.resolved_at is None else (self.resolved_at - self.started_at).total_seconds()


@dataclass(frozen=True)
class IncidentFilter:
    status: str | None = None
    severity: str | None = None
    service: str | None = None  # any of the incident's services
    since: datetime | None = None  # the incident started at or after
    until: datetime | None = None  # ... and at or before

    def matches(self, row: IncidentSummary) -> bool:
        return (
            (self.status is None or row.status == self.status)
            and (self.severity is None or row.severity == self.severity)
            and (self.service is None or self.service in row.services)
            and (self.since is None or row.started_at >= self.since)
            and (self.until is None or row.started_at <= self.until)
        )


@dataclass(frozen=True)
class Cursor:
    """A place in the list: the last incident of the page before. Newest first, so "after" means older than this."""

    started_at: datetime
    incident_id: str

    def encode(self) -> str:
        return base64.urlsafe_b64encode(f"{self.started_at.isoformat()}|{self.incident_id}".encode()).decode()

    @classmethod
    def decode(cls, text: str) -> Cursor:
        try:
            when, _, incident_id = base64.urlsafe_b64decode(text.encode()).decode().partition("|")
            if not incident_id:
                raise ValueError("no id")
            return cls(datetime.fromisoformat(when), incident_id)
        except (binascii.Error, ValueError, UnicodeDecodeError):
            raise ValueError("invalid cursor") from None


def facts_of(state: IncidentState) -> dict[str, object]:
    """What `record` copies out of an incident's state into its row (both stores use the same facts)."""
    return {
        "status": state.status,
        "severity": state.severity,
        "services": list(state.affected_services),
        "root_cause": state.root_cause.statement if state.root_cause else None,
        "used_up_at": used_up_at(state),
    }


def takes(alert: Alert, used_up: datetime | None, follows: str | None) -> bool:
    """Does an incident in reach still take this alert? Not if its looks are used up and the alert is about a later
    moment, unless it was itself opened that way: endless false alarms must not open incident after incident."""
    return used_up is None or follows is not None or alert.payload.window_end <= used_up


class Store(Protocol):
    def setup(self) -> None: ...

    def record(self, state: IncidentState, now: datetime) -> None:
        """Writes the incident's summary row from its state (idempotent: a redelivery rewrites it, which repairs it)."""
        ...

    def list_incidents(self, where: IncidentFilter, first: int, after: Cursor | None) -> list[IncidentSummary]:
        """Up to `first` + 1 incidents, newest first (the extra one only says there is a next page)."""
        ...

    def get_summary(self, incident_id: str) -> IncidentSummary | None: ...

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

    def record(self, state: IncidentState, now: datetime) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """UPDATE agent_incidents
                   SET status = %(status)s::text, severity = %(severity)s::text, services = %(services)s::text[],
                       root_cause = %(root_cause)s::text, used_up_at = %(used_up_at)s::timestamptz,
                       updated_at = %(now)s,
                       resolved_at = CASE WHEN %(status)s::text = 'resolved' THEN coalesce(resolved_at, %(now)s) END
                   WHERE incident_id = %(id)s""",
                {**facts_of(state), "now": now, "id": state.incident_id},
            )

    def list_incidents(self, where: IncidentFilter, first: int, after: Cursor | None) -> list[IncidentSummary]:
        # Every condition is a parameter ("%(x)s"), never text pasted into the query: the filters come from visitors
        conditions = [
            "(%(status)s::text IS NULL OR status = %(status)s::text)",
            "(%(severity)s::text IS NULL OR severity = %(severity)s::text)",
            "(%(service)s::text IS NULL OR %(service)s::text = ANY(services))",
            "(%(since)s::timestamptz IS NULL OR first_alert_at >= %(since)s::timestamptz)",
            "(%(until)s::timestamptz IS NULL OR first_alert_at <= %(until)s::timestamptz)",
            # The cursor: older than the last incident of the page before (same moment: a smaller id)
            "(%(after_at)s::timestamptz IS NULL"
            " OR (first_alert_at, incident_id) < (%(after_at)s::timestamptz, %(after_id)s::text))",
        ]
        params = {
            "status": where.status,
            "severity": where.severity,
            "service": where.service,
            "since": where.since,
            "until": where.until,
            "after_at": after.started_at if after else None,
            "after_id": after.incident_id if after else None,
            "limit": first + 1,
        }
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                f"""SELECT {_COLUMNS} FROM agent_incidents WHERE {" AND ".join(conditions)}
                    ORDER BY first_alert_at DESC, incident_id DESC LIMIT %(limit)s""",
                params,
            ).fetchall()
        return [_summary_row(row) for row in rows]

    def get_summary(self, incident_id: str) -> IncidentSummary | None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM agent_incidents WHERE incident_id = %s", (incident_id,)
            ).fetchone()
        return _summary_row(row) if row else None

    def assign(self, alert: Alert) -> tuple[str, bool]:
        at = alert.occurred_at
        with self._pool.connection() as conn, conn.transaction():  # type: ignore[attr-defined]
            # Held until the transaction ends: two alerts of the same moment can't both open a new incident
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ASSIGN_LOCK,))
            row = conn.execute("SELECT incident_id FROM agent_alerts WHERE event_id = %s", (alert.event_id,)).fetchone()
            if row:  # seen before (Kafka redelivered it): the same incident as the first time
                return _first(row), False
            row = conn.execute(
                """SELECT incident_id, used_up_at, follows FROM agent_incidents
                   WHERE first_alert_at - %(window)s <= %(at)s AND %(at)s <= last_alert_at + %(window)s
                   ORDER BY last_alert_at DESC LIMIT 1""",
                {"at": at, "window": DEDUP_WINDOW},
            ).fetchone()
            before = _first(row) if row else None
            if row and takes(alert, row["used_up_at"], row["follows"]):
                incident_id, created = _first(row), False
                conn.execute(
                    """UPDATE agent_incidents SET first_alert_at = least(first_alert_at, %(at)s),
                       last_alert_at = greatest(last_alert_at, %(at)s) WHERE incident_id = %(id)s""",
                    {"at": at, "id": incident_id},
                )
            else:
                incident_id, created = alert.payload.incident_id, True
                conn.execute(
                    """INSERT INTO agent_incidents (incident_id, first_alert_at, last_alert_at, follows)
                       VALUES (%(id)s, %(at)s, %(at)s, %(follows)s::text)""",
                    {"id": incident_id, "at": at, "follows": before},
                )
            conn.execute(
                "INSERT INTO agent_alerts (event_id, incident_id) VALUES (%s, %s)", (alert.event_id, incident_id)
            )
            return incident_id, created


_COLUMNS = "incident_id, status, severity, services, root_cause, first_alert_at, last_alert_at, resolved_at, updated_at"


def _summary_row(row: object) -> IncidentSummary:
    r: dict[str, object] = row  # type: ignore[assignment]  # the pool's rows are dicts (see _first)
    return IncidentSummary(
        incident_id=str(r["incident_id"]),
        status=str(r["status"]),
        severity=None if r["severity"] is None else str(r["severity"]),
        services=list(r["services"]),  # type: ignore[call-overload]
        root_cause=None if r["root_cause"] is None else str(r["root_cause"]),
        started_at=r["first_alert_at"],  # type: ignore[arg-type]
        last_alert_at=r["last_alert_at"],  # type: ignore[arg-type]
        resolved_at=r["resolved_at"],  # type: ignore[arg-type]
        updated_at=r["updated_at"],  # type: ignore[arg-type]
    )


def _first(row: object) -> str:
    # The pool's connections return rows as dicts (the checkpointer needs that); plain tuples work too
    return str(row["incident_id"] if isinstance(row, dict) else row[0])  # type: ignore[index]


@dataclass
class MemoryStore:
    """The same rules in memory: for tests, and the laptop without a database."""

    incidents: dict[str, tuple[datetime, datetime]] = field(default_factory=dict)  # id → first, last alert
    alerts: dict[str, str] = field(default_factory=dict)  # eventId → incident id
    facts: dict[str, dict[str, object]] = field(default_factory=dict)  # id → what `record` copied from its state
    stamps: dict[str, tuple[datetime, datetime | None]] = field(default_factory=dict)  # id → updated, resolved
    follows: dict[str, str] = field(default_factory=dict)  # id → the used-up incident it was opened after (ADR 0046)

    def setup(self) -> None:
        pass

    def ping(self) -> None:
        pass

    def assign(self, alert: Alert) -> tuple[str, bool]:
        if alert.event_id in self.alerts:
            return self.alerts[alert.event_id], False
        at = alert.occurred_at
        near = [(last, iid) for iid, (first, last) in self.incidents.items() if joins(alert, first, last)]
        before = max(near)[1] if near else None
        used_up = self.facts.get(before, {}).get("used_up_at") if before else None
        if before and takes(alert, used_up, self.follows.get(before)):  # type: ignore[arg-type]
            incident_id = before
            first, last = self.incidents[incident_id]
            self.incidents[incident_id] = (min(first, at), max(last, at))
            created = False
        else:
            incident_id, created = alert.payload.incident_id, True
            self.incidents[incident_id] = (at, at)
            if before:
                self.follows[incident_id] = before
        self.alerts[alert.event_id] = incident_id
        return incident_id, created

    def record(self, state: IncidentState, now: datetime) -> None:
        if state.incident_id not in self.incidents:
            return  # as the database: an UPDATE of a row that isn't there changes nothing
        _, resolved = self.stamps.get(state.incident_id, (now, None))
        resolved = (resolved or now) if state.status == "resolved" else None  # kept from the first time
        self.facts[state.incident_id] = facts_of(state)
        self.stamps[state.incident_id] = (now, resolved)

    def get_summary(self, incident_id: str) -> IncidentSummary | None:
        if incident_id not in self.incidents:
            return None
        first, last = self.incidents[incident_id]
        facts = self.facts.get(incident_id, {})
        updated, resolved = self.stamps.get(incident_id, (last, None))
        return IncidentSummary(
            incident_id=incident_id,
            status=str(facts.get("status", "open")),
            severity=facts.get("severity"),  # type: ignore[arg-type]
            services=list(facts.get("services", [])),  # type: ignore[call-overload]
            root_cause=facts.get("root_cause"),  # type: ignore[arg-type]
            started_at=first,
            last_alert_at=last,
            resolved_at=resolved,
            updated_at=updated,
        )

    def list_incidents(self, where: IncidentFilter, first: int, after: Cursor | None) -> list[IncidentSummary]:
        rows = [row for i in self.incidents if (row := self.get_summary(i)) and where.matches(row)]
        rows.sort(key=lambda r: (r.started_at, r.incident_id), reverse=True)  # newest first, the id breaking ties
        if after is not None:
            rows = [r for r in rows if (r.started_at, r.incident_id) < (after.started_at, after.incident_id)]
        return rows[: first + 1]
