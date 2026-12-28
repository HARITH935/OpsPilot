"""The incident history API (Part B §B5.6, step 12.2, ADR 0025): what the dashboard reads over GraphQL.

    incidents(filter: {status, severity, service, from, to}, first: Int, after: String): IncidentConnection
    incident(id): Incident
    serviceHealth: [ServiceHealth]      serviceLinks: [ServiceLink]      (the Overview's map and cards, live)

Read-only on purpose: there is no mutation in the schema (commands stay REST, live updates stay WebSocket). Anonymous
visitors may read; the gateway rate-limits (12.2b). Guards against queries made to be expensive: depth 6, 10 aliases,
1000 tokens, pages of at most 50, and unexpected errors are masked (a visitor never reads an internal message).

Two sources, on purpose: the **list** and its filters come from the summary rows of the `agent_incidents` table (one
indexed query, app/store.py); the **details** (evidence, hypotheses, timeline, plan) come from the incident's
checkpoint, read only for the incidents a query actually asks details of, through a DataLoader.

`Evidence.detail` (the tools' raw answers: logs, pod output) is deliberately NOT in this schema: the dashboard shows the
one-line summary and the exact query, and raw output could hold anything a service printed.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

import strawberry
from fastapi import Request
from graphql import GraphQLError
from strawberry.dataloader import DataLoader
from strawberry.extensions import MaskErrors, MaxAliasesLimiter, MaxTokensLimiter, QueryDepthLimiter
from strawberry.fastapi import BaseContext, GraphQLRouter
from strawberry.scalars import JSON
from strawberry.types import Info

from app import state as model
from app.cache import (
    TTL_HEALTH,
    TTL_INCIDENT,
    Cache,
    dump_health,
    dump_state,
    dump_summaries,
    dump_summary,
    hash_of,
    parse_health,
    parse_state,
    parse_summaries,
    parse_summary,
)
from app.graph import config
from app.health import Health, HealthReader, HealthUnavailable
from app.store import MAX_PAGE, Cursor, IncidentSummary, Store
from app.store import IncidentFilter as StoreFilter

MAX_DEPTH = 6
MAX_ALIASES = 10
MAX_TOKENS = 1000
STATE_READS_AT_ONCE = 2  # checkpoint reads in parallel: the pool has 4 connections and the consumer needs some


class PublicError(Exception):
    """An error whose message a visitor may read (a bad argument). Any other exception is masked."""


# ── Enums: GraphQL names are UPPER_CASE, the values are what the agent's state holds ────────────────────────────────
@strawberry.enum
class Severity(Enum):
    SEV1 = "SEV1"
    SEV2 = "SEV2"
    SEV3 = "SEV3"


@strawberry.enum
class IncidentStatus(Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    DIAGNOSED = "diagnosed"
    ESCALATED = "escalated"
    RESOLVED = "resolved"


@strawberry.enum
class EvidenceSource(Enum):
    LOGS = "logs"
    METRICS = "metrics"
    TRACES = "traces"
    CHANGES = "changes"
    K8S = "k8s"
    MEMORY = "memory"


# ── What a request carries ─────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Context(BaseContext):
    """One per request: the store, a way to read an incident's checkpoint, live health, the DataLoader, and the
    control-plane cache (12.3; None = every read goes to its source)."""

    store: Store
    load_state: Callable[[str], model.IncidentState | None]  # blocking: called in a thread
    health: HealthReader | None
    cache: Cache | None = None
    states: DataLoader[str, model.IncidentState | None] = field(init=False)
    _gate: asyncio.Semaphore = field(init=False)

    def __post_init__(self) -> None:
        super().__init__()  # the router fills in request and response
        self._gate = asyncio.Semaphore(STATE_READS_AT_ONCE)
        self.states = DataLoader(load_fn=self._load_states)

    async def _load_states(self, ids: list[str]) -> list[model.IncidentState | None]:
        """All the incidents a query asked for at once, each read once, a few at a time. The DataLoader also means
        an incident asked for by several fields (hypotheses, evidence, plan) is read once for the whole request."""

        async def one(incident_id: str) -> model.IncidentState | None:
            async def read() -> model.IncidentState | None:
                async with self._gate:
                    return await asyncio.to_thread(self.load_state, incident_id)

            if self.cache is None:
                return await read()
            # watch_writes: the checkpoint changes while an investigation runs, and only its end invalidates (B5.7)
            return await self.cache.fetch(
                "incident_state",
                f"incident:{incident_id}",
                TTL_INCIDENT,
                read,
                dump_state,
                parse_state,
                watch_writes=True,
            )

        return list(await asyncio.gather(*(one(i) for i in ids)))


Ctx = Info[Context, None]


# ── Types ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@strawberry.type
class Evidence:
    source: EvidenceSource
    summary: str
    query: str  # the exact query that produced it: anyone can run it again
    data_ref: str  # its id: what a hypothesis cites
    timestamp: datetime


@strawberry.type
class Hypothesis:
    id: str
    statement: str
    root_service: str
    category: str
    confidence: float
    supporting: list[str]  # data_refs of the evidence it rests on
    contradicting: list[str]


@strawberry.type
class RemediationPlan:
    action: str
    target: str
    params: JSON
    risk: str
    rationale: str


@strawberry.type
class TimelineEntry:
    at: datetime
    step: str
    summary: str


def _hypothesis(h: model.Hypothesis) -> Hypothesis:
    return Hypothesis(
        id=h.id,
        statement=h.statement,
        root_service=h.root_service,
        category=h.category,
        confidence=h.confidence,
        supporting=list(h.supporting),
        contradicting=list(h.contradicting),
    )


async def _state(info: Ctx, incident_id: str) -> model.IncidentState | None:
    return await info.context.states.load(incident_id)


@strawberry.type
class Incident:
    # From the list's summary row: free for every incident of a page
    id: strawberry.ID
    severity: Severity | None
    status: IncidentStatus
    service: str | None  # the first service that alarmed
    services: list[str]
    started_at: datetime
    last_alert_at: datetime  # the newest alarm: one within 5 minutes joins the incident instead of opening another
    resolved_at: datetime | None
    mttr_seconds: float | None  # first alert to resolved; null while open
    root_cause_summary: str | None  # the root cause in one sentence, for lists

    # From the checkpoint: read only when a query asks for them
    @strawberry.field
    async def root_cause(self, info: Ctx) -> Hypothesis | None:
        state = await _state(info, str(self.id))
        return _hypothesis(state.root_cause) if state and state.root_cause else None

    @strawberry.field
    async def hypotheses(self, info: Ctx) -> list[Hypothesis]:
        state = await _state(info, str(self.id))
        return [_hypothesis(h) for h in state.hypotheses] if state else []

    @strawberry.field
    async def evidence(self, info: Ctx, source: EvidenceSource | None = None) -> list[Evidence]:
        state = await _state(info, str(self.id))
        items = [e for e in state.evidence if source is None or e.source == source.value] if state else []
        return [
            Evidence(
                source=EvidenceSource(e.source),
                summary=e.summary,
                query=e.query,
                data_ref=e.data_ref,
                timestamp=e.timestamp,
            )
            for e in items
        ]

    @strawberry.field
    async def timeline(self, info: Ctx) -> list[TimelineEntry]:
        state = await _state(info, str(self.id))
        return [TimelineEntry(at=t.at, step=t.step, summary=t.summary) for t in state.timeline] if state else []

    @strawberry.field
    async def plan(self, info: Ctx) -> RemediationPlan | None:
        state = await _state(info, str(self.id))
        if not state or not state.plan:
            return None
        p = state.plan
        return RemediationPlan(action=p.action, target=p.target, params=p.params, risk=p.risk, rationale=p.rationale)

    @strawberry.field(description="The postmortem in markdown, once a carried-out plan's recovery was judged (10.5)")
    async def postmortem(self, info: Ctx) -> str | None:
        state = await _state(info, str(self.id))
        return state.postmortem or None if state else None

    @strawberry.field
    async def blast_radius(self, info: Ctx) -> list[str]:
        state = await _state(info, str(self.id))
        return list(state.blast_radius) if state else []

    @strawberry.field
    async def root_candidates(self, info: Ctx) -> list[str]:
        state = await _state(info, str(self.id))
        return list(state.root_candidates) if state else []


def _incident(row: IncidentSummary) -> Incident:
    return Incident(
        id=strawberry.ID(row.incident_id),
        severity=Severity(row.severity) if row.severity else None,
        status=IncidentStatus(row.status),
        service=row.services[0] if row.services else None,
        services=list(row.services),
        started_at=row.started_at,
        last_alert_at=row.last_alert_at,
        resolved_at=row.resolved_at,
        mttr_seconds=row.mttr_seconds,
        root_cause_summary=row.root_cause,
    )


@strawberry.type
class PageInfo:
    has_next_page: bool
    end_cursor: str | None


@strawberry.type
class IncidentEdge:
    cursor: str
    node: Incident


@strawberry.type
class IncidentConnection:
    edges: list[IncidentEdge]
    page_info: PageInfo


@strawberry.input
class IncidentFilter:
    status: IncidentStatus | None = None
    severity: Severity | None = None
    service: str | None = None  # any service of the incident
    from_: datetime | None = strawberry.field(name="from", default=None)  # started at or after
    to: datetime | None = None  # ... and at or before


@strawberry.type
class ServiceHealth:
    name: str
    requests_per_second: float | None
    error_share: float | None  # 0..1; null = no data (never 0 for "nobody called it")
    p95_seconds: float | None


@strawberry.type
class ServiceLink:
    caller: str
    callee: str
    calls: int  # in the last 15 minutes


@strawberry.type
class Query:
    @strawberry.field
    async def incidents(
        self, info: Ctx, filter: IncidentFilter | None = None, first: int = 20, after: str | None = None
    ) -> IncidentConnection:
        if not 1 <= first <= MAX_PAGE:
            raise PublicError(f"first must be between 1 and {MAX_PAGE}")
        try:
            cursor = Cursor.decode(after) if after else None
        except ValueError as e:
            raise PublicError(str(e)) from None
        f = filter or IncidentFilter()
        where = StoreFilter(
            status=f.status.value if f.status else None,
            severity=f.severity.value if f.severity else None,
            service=f.service,
            since=f.from_,
            until=f.to,
        )

        async def read_page() -> list[IncidentSummary]:
            return await asyncio.to_thread(info.context.store.list_incidents, where, first, cursor)

        cache = info.context.cache
        if cache is None:
            rows = await read_page()
        else:
            key = hash_of(where.status, where.severity, where.service, where.since, where.until, first, after)
            rows = await cache.fetch_list("incident_list", key, read_page, dump_summaries, parse_summaries)
        page = rows[:first]  # the store returns one more, only to say there is a next page
        edges = [IncidentEdge(cursor=Cursor(r.started_at, r.incident_id).encode(), node=_incident(r)) for r in page]
        return IncidentConnection(
            edges=edges,
            page_info=PageInfo(has_next_page=len(rows) > first, end_cursor=edges[-1].cursor if edges else None),
        )

    @strawberry.field
    async def incident(self, info: Ctx, id: strawberry.ID) -> Incident | None:
        incident_id = str(id)

        async def read_row() -> IncidentSummary | None:
            return await asyncio.to_thread(info.context.store.get_summary, incident_id)

        cache = info.context.cache
        if cache is None:
            row = await read_row()
        else:
            row = await cache.fetch(
                "incident",
                f"incident:{incident_id}:summary",
                TTL_INCIDENT,
                read_row,
                dump_summary,
                parse_summary,
                watch_writes=True,
            )
        return _incident(row) if row else None

    @strawberry.field
    async def service_health(self, info: Ctx) -> list[ServiceHealth]:
        health = await _health(info)
        return [
            ServiceHealth(
                name=s.name,
                requests_per_second=s.requests_per_second,
                error_share=s.error_share,
                p95_seconds=s.p95_seconds,
            )
            for s in health.services
        ]

    @strawberry.field
    async def service_links(self, info: Ctx) -> list[ServiceLink]:
        health = await _health(info)
        return [ServiceLink(caller=link.caller, callee=link.callee, calls=link.calls) for link in health.links]


async def _health(info: Ctx) -> Health:
    reader = info.context.health
    if reader is None:
        raise PublicError("service health is not available here (no Prometheus and Jaeger configured)")

    async def read() -> Health:
        return await asyncio.to_thread(reader.read)

    try:
        if info.context.cache is None:
            return await read()
        # One entry for both fields: serviceHealth and serviceLinks come from the same Prometheus + Jaeger read
        return await info.context.cache.fetch("health", "metrics:health", TTL_HEALTH, read, dump_health, parse_health)
    except HealthUnavailable as e:
        raise PublicError(str(e)) from None


# ── The schema, its guards and the router ──────────────────────────────────────────────────────────────────────────
def _mask(error: GraphQLError) -> bool:
    """Mask what a visitor must not read: any unexpected exception. A bad argument (PublicError) and the guards' own
    validation errors (depth, aliases, tokens: no original exception) are shown."""
    return error.original_error is not None and not isinstance(error.original_error, PublicError)


schema = strawberry.Schema(
    query=Query,  # no mutation, no subscription: read-only
    extensions=[
        # Factories, not instances: Strawberry makes a fresh extension for every request
        lambda: QueryDepthLimiter(max_depth=MAX_DEPTH),
        lambda: MaxAliasesLimiter(max_alias_count=MAX_ALIASES),
        lambda: MaxTokensLimiter(max_token_count=MAX_TOKENS),
        lambda: MaskErrors(should_mask_error=_mask),
    ],
)


def load_state(graph: Any, incident_id: str) -> model.IncidentState | None:
    values = graph.get_state(config(incident_id)).values
    return model.IncidentState.model_validate(values) if values else None


async def _context(request: Request) -> Context:
    parts = request.app.state.parts
    return Context(
        store=parts.store, load_state=lambda i: load_state(parts.graph, i), health=parts.health, cache=parts.cache
    )


def graphql_router() -> GraphQLRouter[Context, None]:
    # No GraphiQL page (a public API doesn't need a playground), and no queries through GET
    return GraphQLRouter(schema, context_getter=_context, graphql_ide=None, allow_queries_via_get=False)
