"""What the agent knows about one incident (Part B §B5.1), and the alert that starts one (§B2.1 envelope, §B4 payload).

LangGraph keeps one `IncidentState` per incident (its "thread"), saved by the Postgres checkpointer after every step,
so an investigation survives a pod restart. Nodes never change the state in place: each returns the fields it changes,
and LangGraph merges them in (for `alerts` and `timeline` with the reducers below, which add instead of replace).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


# ── The alert: AnomalyDetected as the detector publishes it on opspilot.incidents ──────────────────────────────────
class _Camel(BaseModel):
    # Python names in the code, camelCase on the wire (the detector and the Java services write camelCase JSON)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class Signal(_Camel):
    column: str  # "<service>.<feature>", e.g. "payment-service.restarts"
    error: float  # this feature's reconstruction error in the alarm's window
    normal: float  # its typical error on normal data
    ratio: float  # error / normal: how far out of the ordinary, the worst first

    @property
    def feature(self) -> str:
        return self.column.split(".", 1)[-1]


class AnomalyDetected(_Camel):
    incident_id: str  # the detector's id for its alarm; the agent's incident may gather several of them
    service: str
    score: float
    threshold: float
    top_signals: list[Signal]
    window_start: datetime
    window_end: datetime
    model_version: str


class Alert(_Camel):
    """The envelope (services/common-events' EventEnvelope) with an AnomalyDetected inside. Unknown extra fields
    are ignored, so a newer detector adding one doesn't stop the agent."""

    event_id: str
    event_type: Literal["AnomalyDetected"]
    aggregate_id: str
    occurred_at: datetime
    trace_id: str | None = None
    version: int = 1
    payload: AnomalyDetected


# ── The investigation's pieces (§B5.1; filled from 9.3 on) ─────────────────────────────────────────────────────────
class Evidence(BaseModel):
    source: Literal["logs", "metrics", "traces", "changes", "k8s", "memory"]
    summary: str
    query: str  # the exact query that produced it: a claim can only cite what anyone can run again
    data_ref: str  # its id within the incident, e.g. "logs:3f2a91c0": what a hypothesis cites
    timestamp: datetime  # the moment the data describes (the alert's window for metrics, logs, traces)
    detail: str = ""  # what the tool answered (compact JSON, at most 4 KB): what the LLM reads and claims are checked
    #                   against; `summary` is one line for people (added to B5.1 with Harith's yes, 2026-12-15)


class Hypothesis(BaseModel):
    id: str
    statement: str
    root_service: str
    category: str
    confidence: float = Field(ge=0, le=1)
    supporting: list[str]  # Evidence it rests on (data_ref)
    contradicting: list[str]


class RemediationPlan(BaseModel):
    action: Literal[
        "ROLLBACK_DEPLOYMENT", "RESTART_POD", "SCALE_DEPLOYMENT", "CODE_FIX_PR", "CONFIG_FIX_PR", "NO_ACTION"
    ]
    target: str
    params: dict[str, object]
    risk: Literal["low", "medium", "high"]
    rationale: str


class TimelineEntry(BaseModel):
    at: datetime
    step: str  # the node, e.g. "triage"
    summary: str


# ── Reducers: how a node's answer is merged into what is already there ─────────────────────────────────────────────
def add_alerts(have: list[Alert], new: list[Alert]) -> list[Alert]:
    """Adds alerts not seen yet (by eventId), oldest first: Kafka delivers at least once, so the same alert may
    arrive twice, and it must count once."""
    seen = {a.event_id for a in have}
    return sorted([*have, *(a for a in new if a.event_id not in seen)], key=lambda a: a.occurred_at)


def add_entries(have: list[TimelineEntry], new: list[TimelineEntry]) -> list[TimelineEntry]:
    return [*have, *new]


def add_evidence(have: list[Evidence], new: list[Evidence]) -> list[Evidence]:
    """The five specialists write at the same moment (LangGraph runs them in parallel): each adds its items.

    A data_ref names one piece of evidence in an incident (9.4's hypotheses cite it), so an item whose data_ref is
    already there is left out. It happens when a later round asks the same questions of the same moment: alerts from
    one detector poll share their window end, and the id comes from the question and that moment."""
    seen = {e.data_ref for e in have}
    kept = []
    for item in new:
        if item.data_ref not in seen:
            seen.add(item.data_ref)
            kept.append(item)
    return [*have, *kept]


def add_steps(have: int, new: int) -> int:
    """Each node counts itself (returns 1), parallel ones included: the guardrail's "at most 25 steps" (9.4; per
    look since 9.7, counted from `look_step`)."""
    return have + new


Severity = Literal["SEV1", "SEV2", "SEV3"]
# Why a look began (9.8, ADR 0030): an incident's first alert; a service no look has seen; an alarm after the newest
# look concluded "transient" (healed by itself: an alarm after that contradicts it); alarms that went on 5 minutes
LookCause = Literal["first_alert", "new_service", "after_transient", "alarms_went_on"]


class IncidentState(BaseModel):
    """§B5.1, plus `alerts` (every alert that joined, not only the first), `severity` and `status` (both in §B5.6's
    Incident). `alert` stays the first one, as in §B5.1."""

    incident_id: str
    alerts: Annotated[list[Alert], add_alerts] = []
    alert: dict[str, object] = {}
    severity: Severity | None = None
    # diagnosed: a verified root cause (9.4); escalated: none the agent can stand behind, a human decides
    status: Literal["open", "investigating", "diagnosed", "escalated", "resolved"] = "open"
    affected_services: list[str] = []
    blast_radius: list[str] = []
    root_candidates: list[str] = []  # the dependency analysis' answer (9.3): where the trouble likely starts
    investigated: list[str] = []  # services already looked at: a later alert from one of them starts no new round
    evidence: Annotated[list[Evidence], add_evidence] = []
    hypotheses: list[Hypothesis] = []  # the surviving ones, the most likely first (9.4)
    root_cause: Hypothesis | None = None
    probes: int = 0  # targeted probes in the latest look: at most 3 (B5.2's "loops < 3"; per look since 9.7)
    next_check: str = ""  # what the verifier would check next; the probe's brief
    alternative: str = ""  # the verifier's strongest other explanation (9.7): what the probe should tell apart
    # 9.7, ADR 0028: an incident is looked at again (at most 3 times) when a new service alarms or its alarms continue
    looks: int = 0  # looks started
    look_at: datetime | None = None  # the moment the latest look examined: its newest alert's window end
    # 9.10, ADR 0039 addendum 1: the first look waits a few minutes after the first alarm, so a fault's effects show.
    # The moment it then examines; None while it waits (or when it doesn't: a wait of 0). Addendum 4: also the moment of
    # a later look that the clock started, 5 minutes after the one before
    settled_at: datetime | None = None
    look_step: int = 0  # step_count when the latest look began: its 25 steps count from here
    look_evidence: int = 0  # how many evidence items came before the latest look (earlier looks', shown in short)
    look_tokens: int = 0  # token_usage when the latest look began: its token budget counts from here (9.8, ADR 0030)
    look_cause: LookCause | None = None  # why the latest look began (9.8): one after "transient" is told so
    # The look before the latest one concluded "transient" (healed by itself), and yet alarms came (ADR 0045)
    came_back: bool = False
    concluded: list[str] = []  # each finished look's conclusion, oldest first: what a later look is told
    # 9.9, ADR 0035: the alarmed signals still out of normal at the latest look's moment (app/signals.py); while
    # there is one, the model isn't offered "transient"
    ongoing: list[str] = []
    similar_incidents: list[dict[str, object]] = []
    plan: RemediationPlan | None = None
    approval: Literal["pending", "approved", "rejected"] | None = None
    recovered: bool | None = None
    executed_at: datetime | None = None  # 10.3: when the executor carried out the approved plan; the recovery check
    #                                     (10.5) gives the shop 10 minutes from here (ADR 0032). A fix pull request
    #                                     (10.4): when its sandbox run started
    # 10.4, ADR 0033: a fix pull request is written, tested in the sandbox, and (passed) opened; one retry
    fix_attempts: int = 0  # sandbox runs started for the plan: at most 2
    fix_id: str = ""  # the latest run's id at the executor (12 hex digits; the plan's id on the first attempt)
    fix_note: str = ""  # the failed attempt's edits and the sandbox's summary: what the second attempt is told
    fix_passed: bool = False  # the latest run's tests passed (a pull request follows, if the executor may open one)
    pull_request: str = ""  # its web address, once opened
    postmortem: str = ""  # 10.5: markdown written after the recovery check (app/postmortem.py), "" until then
    step_count: Annotated[int, add_steps] = 0
    token_usage: int = 0
    timeline: Annotated[list[TimelineEntry], add_entries] = []
