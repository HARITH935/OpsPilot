"""The agent's memory (11.1, ADR 0034): past incidents and the runbooks, searched by meaning.

Two tables in the agent's database, next to the incident tables (app/store.py):
- agent_incident_memory: one row per finished incident: what alarmed, what the agent concluded, what was done and how
  it ended (`outcome`), with the text's embedding (app/embedding.py) in a pgvector column;
- agent_runbook_chunks: docs/runbooks/*.md cut at their `##` headings, each section with its embedding.

pgvector adds the `vector(768)` column type and the `<=>` operator (cosine distance: 0 = the same direction, 2 =
opposite). "The 3 nearest stored texts to this one" is then one ORDER BY. With dozens of rows the database compares
the question with every row; an approximate index (HNSW, IVFFlat) is for millions and can miss the nearest, so none.

Layers, as the store's: `Memory` has the rules (what is worth remembering, what text is embedded) and takes an
`Embedder` and a `VectorStore`; `PgVectors` is the SQL, `LocalVectors` the same in plain Python for tests.

Only an incident that ended with an outcome is remembered (`item_of`), and never anything from chaos/scenarios/
(ADR 0018, 0034 decision 6): memory holds what the agent concluded and what then happened.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from langgraph.runtime import Runtime

from app.embedding import DIMENSIONS, Embedder, embedder_from_env
from app.investigation import Context, anchor
from app.remediation import FIX_ACTIONS
from app.state import Alert, Evidence, IncidentState, TimelineEntry
from app.tracing import Tracer

log = logging.getLogger("agent.memory")

Outcome = Literal["recovered", "not_recovered", "rejected", "no_action"]
RUNBOOK_FILE = re.compile(r"^C\d\d\.md$")  # C01.md … C12.md; the folder's README is a table of contents, not a runbook

# One statement per string (the pool prepares every query, see app/pool.py)
SCHEMA = (
    "CREATE EXTENSION IF NOT EXISTS vector",  # the postgres chart creates it for the agent's database (as superuser)
    f"""CREATE TABLE IF NOT EXISTS agent_incident_memory (
        incident_id text PRIMARY KEY,
        service     text NOT NULL,
        category    text NOT NULL,
        root_cause  text NOT NULL,
        remediation text NOT NULL,
        outcome     text NOT NULL,
        summary     text NOT NULL,
        embedding   vector({DIMENSIONS}) NOT NULL,
        created_at  timestamptz NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS agent_runbook_chunks (
        runbook      text NOT NULL,
        section      text NOT NULL,
        body         text NOT NULL,
        content_hash text NOT NULL,
        embedding    vector({DIMENSIONS}) NOT NULL,
        PRIMARY KEY (runbook, section)
    )""",
)


@dataclass(frozen=True)
class MemoryItem:
    incident_id: str
    service: str  # the diagnosed root service
    category: str
    root_cause: str  # the conclusion's statement
    remediation: str  # "ROLLBACK_DEPLOYMENT payment-service"
    outcome: Outcome
    summary: str  # the text that is embedded, and what a later investigation reads
    created_at: datetime


@dataclass(frozen=True)
class Chunk:
    runbook: str  # "C01"
    section: str  # "Confirm it"
    body: str  # the text that is embedded: the runbook's title, the section's name, the section
    content_hash: str  # of `body`: a changed runbook is embedded again, an unchanged one is not


@dataclass(frozen=True)
class IncidentHit:
    item: MemoryItem
    distance: float  # cosine distance: smaller is more alike


@dataclass(frozen=True)
class RunbookHit:
    chunk: Chunk
    distance: float


class VectorStore(Protocol):
    def setup(self) -> None: ...

    def put_incident(self, item: MemoryItem, vector: list[float]) -> None:
        """Insert, or replace the row of the same incident_id (a run that ends twice remembers once)."""
        ...

    def nearest_incidents(self, vector: list[float], k: int) -> list[IncidentHit]: ...

    def chunk_hashes(self) -> dict[tuple[str, str], str]: ...

    def put_chunk(self, chunk: Chunk, vector: list[float]) -> None: ...

    def drop_chunk(self, runbook: str, section: str) -> None: ...

    def nearest_chunks(self, vector: list[float], k: int) -> list[RunbookHit]: ...


# ── What is remembered ───────────────────────────────────────────────────────────────────────────────────────────────
def symptoms_of(alerts: Sequence[Alert]) -> str:
    """What alarmed, in words: the services and each one's three most unusual signals. The same text is the question
    asked at the start of a new incident (11.2) and the first part of what is stored."""
    seen: dict[str, list[str]] = {}
    for alert in alerts:
        signals = seen.setdefault(alert.payload.service, [])
        signals += [s.feature for s in alert.payload.top_signals[:3] if s.feature not in signals]
    return "; ".join(
        f"{service} alarmed on {', '.join(signals) or 'unknown signals'}" for service, signals in seen.items()
    )


def item_of(state: IncidentState, now: datetime) -> MemoryItem | None:
    """The incident as memory, or None while there is nothing to remember: no diagnosis, or no outcome yet (a plan
    still waiting for an answer, an approved one not carried out). An unverified diagnosis is never advice."""
    root, plan = state.root_cause, state.plan
    if root is None or plan is None:
        return None
    outcome = outcome_of(state)
    if outcome is None:
        return None
    remediation = f"{plan.action} {plan.target}"
    summary = (
        f"{symptoms_of(state.alerts)}. Root cause: {root.statement} ({root.root_service}, {root.category}). "
        f"Action: {remediation}; outcome: {outcome.replace('_', ' ')}."
    )
    return MemoryItem(
        state.incident_id, root.root_service, root.category, root.statement, remediation, outcome, summary, now
    )


def outcome_of(state: IncidentState) -> Outcome | None:
    plan = state.plan
    if plan is None:
        return None
    if plan.action == "NO_ACTION":
        return "no_action"
    if state.approval == "rejected":
        return "rejected"
    if plan.action in FIX_ACTIONS:  # its outcome is a human's merge and a release, which the agent never sees (10.4)
        return None
    if state.executed_at is not None and state.recovered is not None:  # carried out, and the recovery check answered
        return "recovered" if state.recovered else "not_recovered"
    return None


def chunks_of(folder: Path) -> list[Chunk]:
    """The runbooks in `folder` cut at their `## ` headings. The title (the first line) goes in front of every
    section, so a piece says which failure it is about."""
    chunks = []
    for path in sorted(folder.iterdir()):
        if not RUNBOOK_FILE.match(path.name):
            continue
        title, sections = _sections(path.read_text(encoding="utf-8"))
        for name, text in sections:
            body = f"{title}\n## {name}\n{text}".strip()
            chunks.append(Chunk(path.stem, name, body, hashlib.sha256(body.encode()).hexdigest()))
    return chunks


def _sections(markdown: str) -> tuple[str, list[tuple[str, str]]]:
    title = ""
    sections: list[tuple[str, list[str]]] = []
    for line in markdown.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif sections:
            sections[-1][1].append(line)
    return title, [(name, "\n".join(lines).strip()) for name, lines in sections if any(x.strip() for x in lines)]


# ── The memory ───────────────────────────────────────────────────────────────────────────────────────────────────────
class Memory:
    def __init__(self, embedder: Embedder, vectors: VectorStore) -> None:
        self._embedder = embedder
        self._vectors = vectors

    def setup(self) -> None:
        self._vectors.setup()

    def index_runbooks(self, chunks: Sequence[Chunk]) -> int:
        """Brings the stored runbook sections up to date: new and changed ones are embedded, ones that are gone
        removed, unchanged ones left alone (the model is only asked for what changed). Returns how many it embedded."""
        have = self._vectors.chunk_hashes()
        wanted = {(c.runbook, c.section) for c in chunks}
        for runbook, section in have.keys() - wanted:
            self._vectors.drop_chunk(runbook, section)
        todo = [c for c in chunks if have.get((c.runbook, c.section)) != c.content_hash]
        for chunk, vector in zip(todo, self._embedder.embed([c.body for c in todo]), strict=True):
            self._vectors.put_chunk(chunk, vector)
        return len(todo)

    def store(self, item: MemoryItem) -> None:
        self._vectors.put_incident(item, self._embedder.embed([item.summary])[0])

    def remember(self, state: IncidentState, now: datetime) -> MemoryItem | None:
        """Stores the incident if it has an outcome (`item_of`). Returns what was stored."""
        item = item_of(state, now)
        if item is not None:
            self.store(item)
        return item

    def similar_incidents(self, text: str, k: int = 3) -> list[IncidentHit]:
        return self._vectors.nearest_incidents(self._embedder.embed([text], query=True)[0], k)

    def runbook_sections(self, text: str, k: int = 3) -> list[RunbookHit]:
        return self._vectors.nearest_chunks(self._embedder.embed([text], query=True)[0], k)


# ── Postgres ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _literal(vector: list[float]) -> str:
    """pgvector reads a vector from text, "[0.1,0.2,…]", cast with ::vector in the query: no extra Python package."""
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


class PgVectors:
    def __init__(self, pool: object) -> None:
        self._pool = pool  # the psycopg pool of the store and the checkpointer

    def setup(self) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            for statement in SCHEMA:
                conn.execute(statement)

    def put_incident(self, item: MemoryItem, vector: list[float]) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """INSERT INTO agent_incident_memory
                       (incident_id, service, category, root_cause, remediation, outcome, summary, embedding,
                        created_at)
                   VALUES (%(id)s, %(service)s, %(category)s, %(root_cause)s, %(remediation)s, %(outcome)s,
                           %(summary)s, %(vec)s::vector, %(at)s)
                   ON CONFLICT (incident_id) DO UPDATE SET
                       service = excluded.service, category = excluded.category, root_cause = excluded.root_cause,
                       remediation = excluded.remediation, outcome = excluded.outcome, summary = excluded.summary,
                       embedding = excluded.embedding""",
                {
                    "id": item.incident_id,
                    "service": item.service,
                    "category": item.category,
                    "root_cause": item.root_cause,
                    "remediation": item.remediation,
                    "outcome": item.outcome,
                    "summary": item.summary,
                    "vec": _literal(vector),
                    "at": item.created_at,
                },
            )

    def nearest_incidents(self, vector: list[float], k: int) -> list[IncidentHit]:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                """SELECT incident_id, service, category, root_cause, remediation, outcome, summary, created_at,
                          embedding <=> %(vec)s::vector AS distance
                   FROM agent_incident_memory ORDER BY distance, incident_id LIMIT %(k)s""",
                {"vec": _literal(vector), "k": k},
            ).fetchall()
        return [IncidentHit(_item(row), float(row["distance"])) for row in rows]

    def chunk_hashes(self) -> dict[tuple[str, str], str]:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            rows = conn.execute("SELECT runbook, section, content_hash FROM agent_runbook_chunks").fetchall()
        return {(row["runbook"], row["section"]): row["content_hash"] for row in rows}

    def put_chunk(self, chunk: Chunk, vector: list[float]) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """INSERT INTO agent_runbook_chunks (runbook, section, body, content_hash, embedding)
                   VALUES (%(runbook)s, %(section)s, %(body)s, %(hash)s, %(vec)s::vector)
                   ON CONFLICT (runbook, section) DO UPDATE SET
                       body = excluded.body, content_hash = excluded.content_hash, embedding = excluded.embedding""",
                {
                    "runbook": chunk.runbook,
                    "section": chunk.section,
                    "body": chunk.body,
                    "hash": chunk.content_hash,
                    "vec": _literal(vector),
                },
            )

    def drop_chunk(self, runbook: str, section: str) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "DELETE FROM agent_runbook_chunks WHERE runbook = %(runbook)s AND section = %(section)s",
                {"runbook": runbook, "section": section},
            )

    def nearest_chunks(self, vector: list[float], k: int) -> list[RunbookHit]:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            rows = conn.execute(
                """SELECT runbook, section, body, content_hash, embedding <=> %(vec)s::vector AS distance
                   FROM agent_runbook_chunks ORDER BY distance, runbook, section LIMIT %(k)s""",
                {"vec": _literal(vector), "k": k},
            ).fetchall()
        return [
            RunbookHit(Chunk(r["runbook"], r["section"], r["body"], r["content_hash"]), float(r["distance"]))
            for r in rows
        ]


def _item(row: dict[str, object]) -> MemoryItem:
    return MemoryItem(
        incident_id=str(row["incident_id"]),
        service=str(row["service"]),
        category=str(row["category"]),
        root_cause=str(row["root_cause"]),
        remediation=str(row["remediation"]),
        outcome=row["outcome"],  # type: ignore[arg-type]
        summary=str(row["summary"]),
        created_at=row["created_at"],  # type: ignore[arg-type]
    )


# ── The same in memory ───────────────────────────────────────────────────────────────────────────────────────────────
def _distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norms = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return 1 - dot / norms if norms else 1.0  # an empty text has no direction: as far as "unrelated"


class LocalVectors:
    """For tests and the laptop without a database: the same rules in plain Python (a dict per table)."""

    def __init__(self) -> None:
        self._incidents: dict[str, tuple[MemoryItem, list[float]]] = {}
        self._chunks: dict[tuple[str, str], tuple[Chunk, list[float]]] = {}

    def setup(self) -> None:
        pass

    def put_incident(self, item: MemoryItem, vector: list[float]) -> None:
        self._incidents[item.incident_id] = (item, vector)

    def nearest_incidents(self, vector: list[float], k: int) -> list[IncidentHit]:
        hits = [IncidentHit(item, _distance(vec, vector)) for item, vec in self._incidents.values()]
        return sorted(hits, key=lambda h: (h.distance, h.item.incident_id))[:k]

    def chunk_hashes(self) -> dict[tuple[str, str], str]:
        return {key: chunk.content_hash for key, (chunk, _) in self._chunks.items()}

    def put_chunk(self, chunk: Chunk, vector: list[float]) -> None:
        self._chunks[(chunk.runbook, chunk.section)] = (chunk, vector)

    def drop_chunk(self, runbook: str, section: str) -> None:
        self._chunks.pop((runbook, section), None)

    def nearest_chunks(self, vector: list[float], k: int) -> list[RunbookHit]:
        hits = [RunbookHit(chunk, _distance(vec, vector)) for chunk, vec in self._chunks.values()]
        return sorted(hits, key=lambda h: (h.distance, h.chunk.runbook, h.chunk.section))[:k]


# ── The graph's step ─────────────────────────────────────────────────────────────────────────────────────────────────
def store_memory_node(
    memory: Memory | None, tracer: Tracer | None = None
) -> Callable[[IncidentState, Runtime[Context]], dict[str, Any]]:
    """`store_memory` (B5.2): where a run that has a conclusion ends. It remembers the incident if it has an outcome
    and otherwise does nothing, not even a timeline line: it is reached by every ending of a diagnosed incident, and
    most have no outcome yet. Memory helps, it is not a dependency: a failure is logged and noted, never the incident's.
    Not wrapped by the graph's `traced`: that would open a span for every pass, and the trace keeps one span per
    timeline line (investigation-check.sh counts them). A span is opened here only when something is stored."""
    tracer = tracer or Tracer()

    def store_memory(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
        if memory is None:
            return {}
        now = runtime.context.clock()
        item = item_of(state, now)
        if item is None:
            return {}
        try:
            with tracer.observe("store_memory") as span:
                memory.store(item)
                span.update(output=f"remembered: {item.outcome}")
        except Exception as e:  # the model, the database or the files: whichever, the investigation is already done
            log.warning("memory: incident %s not stored: %s: %s", state.incident_id, type(e).__name__, e)
            return {"timeline": [TimelineEntry(at=now, step="store_memory", summary=f"not stored: {type(e).__name__}")]}
        return {"timeline": [TimelineEntry(at=now, step="store_memory", summary=f"remembered: {item.outcome}")]}

    return store_memory


# ── Recalling, inside a look (11.2) ─────────────────────────────────────────────────────────────────────────────────
RUNBOOK_HITS = 3  # runbook sections shown to the model
INCIDENT_HITS = 3  # earlier incidents shown to the model
RUNBOOK_MAX_DISTANCE = 0.6  # farther than this (cosine distance) a section isn't about this trouble: left out
INCIDENT_MAX_DISTANCE = 0.6
QUERY_CHARS = 1500  # bge reads at most 512 tokens (~2000 characters); the evidence's one-liners are cut to fit
LINE_CHARS = 150
DETAIL_CHARS = 1500  # how much of a runbook section the model is shown


def query_of(state: IncidentState) -> str:
    """What this look is about, as one text to search the runbooks with: what alarmed, then the one-line summary of each
    piece of evidence the specialists brought. Fixed before the first measurement (11.2), so that the measurement
    says something about it (ADR 0034 addendum)."""
    lines = [" ".join(e.summary.split())[:LINE_CHARS] for e in state.evidence if e.source != "memory"]
    return f"{symptoms_of(state.alerts)}. {'; '.join(lines)}"[:QUERY_CHARS]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def runbook_evidence(hit: RunbookHit, query: str, at: datetime) -> Evidence:
    chunk = hit.chunk
    first = " ".join(chunk.body.split("\n", 2)[-1].split())[:200]
    return Evidence(
        source="memory",
        summary=f'runbook {chunk.runbook}, "{chunk.section}": {first}',
        query=f"runbook_sections(k={RUNBOOK_HITS}) distance {hit.distance:.2f}",
        data_ref=f"memory:{chunk.runbook}:{_slug(chunk.section)}",
        timestamp=at,
        detail=chunk.body[:DETAIL_CHARS],
    )


def incident_evidence(hit: IncidentHit, at: datetime) -> Evidence:
    item = hit.item
    return Evidence(
        source="memory",
        summary=f"an earlier incident ({item.outcome.replace('_', ' ')}): {item.summary}",
        query=f"similar_incidents(k={INCIDENT_HITS}) distance {hit.distance:.2f}",
        data_ref=f"memory:{item.incident_id[:8]}",
        timestamp=at,
        detail="",
    )


def recall_memory_node(
    memory: Memory | None, tracer: Tracer | None = None
) -> Callable[[IncidentState, Runtime[Context]], dict[str, Any]]:
    """`recall_memory` (B5.2), between `gather` and `hypotheses`: the runbook sections and the earlier incidents
    most like this one become evidence from the source "memory" (with the query used, as all evidence has), which
    the model reads and may cite like any other. Retrieval is code, not the model's choice: the same incident finds
    the same things, at no token cost. Only on the way to the model: without one the look ends at `gather`.
    Its span (its own, like store_memory's) exists only when a memory does something: a pod without one is unchanged."""
    tracer = tracer or Tracer()

    def recall_memory(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
        if memory is None:
            return {}
        now, at = runtime.context.clock(), anchor(state)
        try:
            with tracer.observe("recall_memory") as span:
                sections = [
                    h
                    for h in memory.runbook_sections(query_of(state), RUNBOOK_HITS)
                    if h.distance <= RUNBOOK_MAX_DISTANCE
                ]
                past = [
                    h
                    for h in memory.similar_incidents(symptoms_of(state.alerts), INCIDENT_HITS)
                    if h.distance <= INCIDENT_MAX_DISTANCE and h.item.incident_id != state.incident_id
                ]
                span.update(output=f"{len(sections)} runbook sections, {len(past)} earlier incidents")
        except Exception as e:  # the model, the database or the files: the look goes on without memory
            log.warning("memory: incident %s: nothing recalled: %s: %s", state.incident_id, type(e).__name__, e)
            text = f"memory unavailable: {type(e).__name__}"
            return {"step_count": 1, "timeline": [TimelineEntry(at=now, step="recall_memory", summary=text)]}
        found = [runbook_evidence(h, query_of(state), at) for h in sections] + [incident_evidence(h, at) for h in past]
        books = ", ".join(dict.fromkeys(h.chunk.runbook for h in sections))
        said = (
            f"recalled {len(sections)} runbook sections ({books}) and {len(past)} earlier incidents"
            if found
            else "recalled nothing close"
        )
        return {
            "evidence": found,
            "similar_incidents": [
                {
                    "incident_id": h.item.incident_id,
                    "outcome": h.item.outcome,
                    "remediation": h.item.remediation,
                    "distance": round(h.distance, 3),
                }
                for h in past
            ],
            "step_count": 1,
            "timeline": [TimelineEntry(at=now, step="recall_memory", summary=said)],
        }

    return recall_memory


# ── At start ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def memory_from_env(env: Mapping[str, str], pool: object) -> Memory | None:
    """The memory of this pod, or None (the investigation then runs as before): no model folder (EMBEDDING_MODEL_DIR,
    which the image sets), MEMORY_ENABLED=false (11.3's with-and-without comparison), or the database refuses its
    tables. The runbooks are embedded in a thread of their own: ~80 sections on a CPU take a minute at the first
    start, and the pod must be ready before that."""
    if env.get("MEMORY_ENABLED", "true").lower() == "false":
        return None
    embedder = embedder_from_env(env)
    if embedder is None:
        return None
    memory = Memory(embedder, PgVectors(pool))
    try:
        memory.setup()
    except Exception as e:  # e.g. the pgvector extension is missing: say so once, run without a memory
        log.error("memory is off: its tables could not be set up: %s: %s", type(e).__name__, e)
        return None
    folder = Path(env.get("RUNBOOKS_DIR", "/srv/runbooks"))
    threading.Thread(target=_index_runbooks, args=(memory, folder), daemon=True, name="runbook-index").start()
    return memory


def _index_runbooks(memory: Memory, folder: Path) -> None:
    try:
        chunks = chunks_of(folder)
        embedded = memory.index_runbooks(chunks)
        log.info("memory: %d runbook sections, %d embedded now", len(chunks), embedded)
    except Exception as e:  # the folder missing, the model failing, the database away: logged, never fatal
        log.error("memory: runbooks not indexed: %s: %s", type(e).__name__, e)
