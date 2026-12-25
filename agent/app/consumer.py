"""From an AnomalyDetected on opspilot.incidents to an incident step: `Handler` does one message, `ConsumerLoop` reads
Kafka and calls it.

At least once: the offset is committed only after the step is saved, so a crash means the message comes again; the
store and the graph both recognise an alert they have seen (eventId), so it then counts once.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import ValidationError

from app.cache import Cache
from app.execution import remediating
from app.executor_client import Executor
from app.fixer import Fixer
from app.graph import (
    config,
    continue_execution,
    current,
    has_alert,
    resume_approval,
    resume_recovery,
    run_alert,
    run_settled,
    waiting_at,
    waiting_for_approval,
)
from app.investigation import RELOOK, due_at, settling
from app.llm import Guarded
from app.recovery import fix_verdict
from app.remediation import FIX_ACTIONS, plan_id
from app.state import Alert, IncidentState
from app.store import IncidentFilter, Store
from app.timeline import Publisher, PublishError, step_event
from app.tools import Tools
from app.tracing import Tracer

if TYPE_CHECKING:
    from app.recovery import RecoveryCheck

log = logging.getLogger("agent")

Outcome = Literal["new_incident", "joined", "duplicate", "invalid"]
Refusal = Literal["not_found", "not_waiting", "plan_changed", "busy"]
DECIDE_WAIT = 2.0  # seconds an admin's answer waits for the incident's current run (the gateway's timeout is 3 s)
REMEDIATE_WAIT = 0.5  # seconds the Remediator waits for an incident's lock; busy → the next tick, 15 s later
# 10.4: fix_started (a sandbox run began), fix_passed (its tests passed), fix_failed (they failed, or no answer)
REMEDIATION_RESULTS = (
    "executed",
    "not_carried_out",
    "recovered",
    "not_recovered",
    "fix_started",
    "fix_passed",
    "fix_failed",
)
WAITS = ("execute", "verify_recovery", "verify_fix")  # the steps an approved plan's run pauses at


class Retry(Exception):
    """The message couldn't be handled for a reason that passes (the database is away): read it again later."""


class DecisionRefused(Exception):
    """The admin's answer can't be applied (10.2); `reason` says why, for the HTTP status and the message."""

    def __init__(self, reason: Refusal, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass
class Counters:
    alerts: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(("new_incident", "joined", "duplicate", "invalid"), 0)
    )
    steps_published: int = 0
    publish_failures: int = 0
    retries: int = 0
    investigations: int = 0  # rounds of evidence gathering (9.3)
    remediations: dict[str, int] = field(default_factory=lambda: dict.fromkeys(REMEDIATION_RESULTS, 0))  # 10.3, 10.5


@dataclass
class Handler:
    store: Store
    graph: Any
    publisher: Publisher
    counters: Counters = field(default_factory=Counters)
    transient: tuple[type[BaseException], ...] = ()  # errors that mean "try again" (psycopg.OperationalError)
    tools: Callable[[], AbstractContextManager[Tools]] | None = None  # a tool session per alert; None: no investigation
    llm: Guarded | None = None  # the guarded model (9.4); None: the investigation stops at the evidence
    tracer: Tracer = field(default_factory=Tracer)  # Langfuse (9.5); the default traces nothing
    cache: Cache | None = None  # the GraphQL cache (12.3): told what changed; the investigation itself never reads it
    executor: Executor | None = None  # 10.3: carries out approved plans (another pod); None: nothing carries them out
    on_approved: Callable[[str], None] | None = None  # 10.3: told an approved plan now waits (the Remediator's watch)
    fixer: Fixer | None = None  # 10.4: writes an approved fix pull request's files; None: those go to a human
    settle: timedelta = timedelta(0)  # 9.10: the first look waits this long after the first alarm; 0: it doesn't
    _due: dict[str, datetime] = field(default_factory=dict, repr=False)  # incident → when its next look is due
    _due_read: bool = field(default=False, repr=False)  # incidents an earlier pod left waiting were picked up
    # One run at a time per incident (10.2): the consumer's alert and an admin's answer both write the incident's
    # checkpoint, and two writers at once could lose one of the writes. Different incidents never wait for each other.
    _locks: dict[str, threading.Lock] = field(default_factory=dict, repr=False)
    _locks_guard: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def handle(self, value: bytes | None) -> Outcome:
        try:
            alert = Alert.model_validate_json(value or b"")
        except ValidationError as e:
            # Not an alert we understand: skipping it is the only way the alerts behind it get through
            log.error("skipped a message that isn't an AnomalyDetected: %s", e.errors(include_url=False)[:3])
            return self._count("invalid")
        try:
            outcome = self._handle(alert)
        except self.transient as e:
            self.counters.retries += 1
            raise Retry(str(e)) from e
        return self._count(outcome)

    def _lock(self, incident_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(incident_id, threading.Lock())

    def _handle(self, alert: Alert) -> Outcome:
        incident_id, created = self.store.assign(alert)
        with self._lock(incident_id):
            return self._handle_locked(alert, incident_id, created)

    def _handle_locked(self, alert: Alert, incident_id: str, created: bool) -> Outcome:
        # assign() has just made the incident's row, or moved its last alert: every cached list is already stale (a list
        # page read before this would otherwise hide the new incident for its whole TTL, the whole investigation long)
        self._changed(incident_id)
        if has_alert(self.graph, incident_id, alert.event_id):
            log.info("alert %s already in incident %s", alert.event_id, incident_id, extra={"incident_id": incident_id})
            # A redelivery: the checkpoint has the alert, but the pod may have died before the list's row was written.
            # Writing it again is harmless (same state, same row) and repairs it (ADR 0025).
            known = current(self.graph, incident_id)
            self._record(known, incident_id)
            self._wait_for(known)
            return "duplicate"
        before = 0 if created else len(current(self.graph, incident_id).timeline)

        # The incident list's row (12.2) follows every step (12.6): severity at triage, the services, the root cause,
        # each after its checkpoint, so a list read during an investigation shows where it stands. The last call is the
        # finished state; the steps go out to the timeline after it.
        def progress(state: IncidentState) -> None:
            self._record(state, incident_id)

        if self.tools is None:
            state = run_alert(self.graph, incident_id, alert, tracer=self.tracer, on_progress=progress)
        else:
            with self.tools() as tools:  # servers start only if the graph investigates; all stop here
                state = run_alert(self.graph, incident_id, alert, tools, self.llm, self.tracer, progress, self.settle)
        self._wait_for(state)
        self.counters.investigations += sum(1 for e in state.timeline[before:] if e.step == "gather")
        self._publish(state, incident_id, before)
        return "new_incident" if created else "joined"

    def _wait_for(self, state: IncidentState) -> None:
        """Note when the clock starts the incident's next look, or that it doesn't (any more)."""
        at = due_at(state, self.settle) if self.tools is not None and remediating(state) is None else None
        if at is None:
            self._due.pop(state.incident_id, None)
        else:
            self._due[state.incident_id] = at

    def look_if_due(self, now: datetime) -> str | None:
        """The look of one incident whose wait is over (9.10), the longest due first; its id, or None. Called by the
        consumer's own thread between messages, so investigations still run one after another. What waits is kept in
        memory only: a new pod finds it again, first looks among the incidents still "open", later ones among the
        others, if not due for more than 5 minutes already (an old incident must not be looked at again)."""
        if self.tools is None or self.settle <= timedelta(0):
            return None
        try:
            if not self._due_read:
                for status in ("open", "investigating", "diagnosed", "escalated"):
                    for row in self.store.list_incidents(IncidentFilter(status=status), first=50, after=None):
                        state = current(self.graph, row.incident_id)
                        self._wait_for(state)
                        if not settling(state, self.settle) and self._due.get(row.incident_id, now) < now - RELOOK:
                            del self._due[row.incident_id]
                self._due_read = True
            ready = [i for i, at in sorted(self._due.items(), key=lambda d: d[1]) if at <= now]
            if not ready:
                return None
            incident_id = ready[0]
            with self._lock(incident_id), self.tools() as tools:
                state = current(self.graph, incident_id)
                at = due_at(state, self.settle) if remediating(state) is None else None
                if at is not None and at <= now:
                    before = len(state.timeline)
                    done = run_settled(
                        self.graph,
                        incident_id,
                        at,
                        tools,
                        self.llm,
                        self.tracer,
                        lambda s: self._record(s, incident_id),
                    )
                    self.counters.investigations += 1
                    self._publish(done, incident_id, before)
            self._due.pop(incident_id, None)
        except self.transient as e:
            self.counters.retries += 1
            raise Retry(str(e)) from e
        return incident_id

    def decide(self, incident_id: str, decision: str, expected_plan: str, by: str) -> IncidentState:
        """An admin's yes or no to the plan an incident waits on (10.2). `expected_plan` is the id of the plan the
        admin was looking at: if a newer look has replaced it meanwhile, the answer is refused, never applied blind."""
        if not self.graph.get_state(config(incident_id)).values:
            raise DecisionRefused("not_found", f"no incident {incident_id}")
        lock = self._lock(incident_id)
        if not lock.acquire(timeout=DECIDE_WAIT):
            raise DecisionRefused("busy", "the incident is being investigated; try again in a moment")
        try:
            state = current(self.graph, incident_id)
            if state.plan is None or not waiting_for_approval(self.graph, incident_id):
                raise DecisionRefused("not_waiting", "no plan of this incident is waiting for an answer")
            if plan_id(state.plan) != expected_plan:
                raise DecisionRefused("plan_changed", f"the plan is now {plan_id(state.plan)}: look at it again")
            before = len(state.timeline)
            done = resume_approval(
                self.graph, incident_id, decision, by, self.tracer, lambda s: self._record(s, incident_id)
            )
            self._publish(done, incident_id, before)
        finally:
            lock.release()
        if self.on_approved is not None and "execute" in waiting_at(self.graph, incident_id):
            self.on_approved(incident_id)  # the Remediator carries it out within its next tick (ADR 0032)
        return done

    def remediate(self, incident_id: str, check: RecoveryCheck, now: datetime) -> bool:
        """One step of an approved plan (the Remediator calls this every 15 s): carry it out if it waits before
        `execute`; else give `verify_recovery` (or `verify_fix`) its verdict once the check (or the sandbox) has one.
        True when there is nothing left to do for this incident. Writing a fix (two or three model calls) holds the
        incident's lock for a minute or two: its alerts wait meanwhile, an admin's answer is told "busy"."""
        lock = self._lock(incident_id)
        if not lock.acquire(timeout=REMEDIATE_WAIT):
            return False  # an alert or an answer is being handled: next tick
        try:
            waiting = waiting_at(self.graph, incident_id)
            if not set(WAITS) & set(waiting):
                return True
            state = current(self.graph, incident_id)
            before = len(state.timeline)

            def progress(s: IncidentState) -> None:
                self._record(s, incident_id)

            if "execute" in waiting:
                done = continue_execution(self.graph, incident_id, self.executor, self.tracer, progress, self.fixer)
                fix = done.plan is not None and done.plan.action in FIX_ACTIONS
                result = "not_carried_out" if done.executed_at is None else "fix_started" if fix else "executed"
                self.counters.remediations[result] += 1
            elif "verify_fix" in waiting:
                verdict = fix_verdict(self.executor, state, now)
                if verdict is None:
                    return False
                done = resume_recovery(self.graph, incident_id, verdict, self.tracer, progress, kind="fix")
                self.counters.remediations["fix_failed" if verdict["state"] == "failed" else "fix_passed"] += 1
            else:
                verdict = check.judge(state, now)
                if verdict is None:
                    return False
                done = resume_recovery(self.graph, incident_id, verdict, self.tracer, progress)
                self.counters.remediations["recovered" if done.recovered else "not_recovered"] += 1
            self._publish(done, incident_id, before)
            # Done when it waits at none of them; a fix that failed its first tests waits before execute again
            return not set(WAITS) & set(waiting_at(self.graph, incident_id))
        except self.transient as e:  # the database is away: the same step next tick
            log.warning("remediation step postponed: %s", e, extra={"incident_id": incident_id})
            return False
        finally:
            lock.release()

    def waiting_remediations(self) -> list[str]:
        """Approved incidents waiting at a step (after a restart): diagnosed ones whose thread is paused there."""
        rows = self.store.list_incidents(IncidentFilter(status="diagnosed"), first=50, after=None)
        return [r.incident_id for r in rows if set(WAITS) & set(waiting_at(self.graph, r.incident_id))]

    def _publish(self, state: IncidentState, incident_id: str, before: int) -> None:
        """The steps after the first `before` go to the timeline topic (a failed one stays in the checkpoint)."""
        for entry in state.timeline[before:]:
            log.info("%s: %s", entry.step, entry.summary, extra={"incident_id": incident_id})
            event = step_event(state, entry)
            try:
                self.publisher.publish(incident_id, event.to_json())
                self.counters.steps_published += 1
            except PublishError as e:
                self.counters.publish_failures += 1
                log.warning("step not published to the timeline: %s", e, extra={"incident_id": incident_id})

    def _record(self, state: IncidentState, incident_id: str) -> None:
        self.store.record(state, datetime.now(UTC))
        self._changed(incident_id)

    def _changed(self, incident_id: str) -> None:
        if self.cache is not None:
            # After the write, so the next read sees it. Never raises: a Redis outage must not retry the alert
            self.cache.incident_changed(incident_id)

    def _count(self, outcome: Outcome) -> Outcome:
        self.counters.alerts[outcome] += 1
        return outcome


class Message(Protocol):
    def error(self) -> Any: ...
    def value(self) -> bytes | None: ...
    def topic(self) -> str: ...
    def partition(self) -> int: ...
    def offset(self) -> int: ...


class Consumer(Protocol):
    """The part of confluent_kafka.Consumer the loop uses (tests hand in a fake)."""

    def poll(self, timeout: float) -> Message | None: ...
    def commit(self, message: Message, asynchronous: bool) -> Any: ...
    def seek(self, partition: Any) -> None: ...
    def close(self) -> None: ...


def kafka_consumer(bootstrap: str, topic: str, group: str) -> Consumer:
    from confluent_kafka import Consumer as KafkaConsumer

    from app.timeline import kafka_logger

    consumer = KafkaConsumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": group,
            "client.id": "opspilot-agent",
            "enable.auto.commit": False,  # committed by us, after the step is saved
            # A new group starts at the oldest alert still on the topic, not the next one: an alert published while
            # the agent wasn't running yet is still investigated. Re-reading is safe (seen alerts count once).
            "auto.offset.reset": "earliest",
            # An alert is handled inside this loop, and a round with the LLM (9.4) takes minutes: 2-8 model calls of
            # 10-30 s, more when Gemini is busy. Kafka drops a consumer that doesn't poll within this time (default
            # 5 min); 30 min is above the worst case the timeouts allow, so a slow round is never a "dead" consumer.
            "max.poll.interval.ms": 1_800_000,
        },
        logger=kafka_logger(),
    )
    consumer.subscribe([topic])
    return consumer  # type: ignore[return-value]


def _rewind(consumer: Consumer, message: Message) -> None:
    from confluent_kafka import TopicPartition

    consumer.seek(TopicPartition(message.topic(), message.partition(), message.offset()))


class ConsumerLoop:
    """Polls in its own thread. A Retry rewinds to the same message after `backoff` seconds; any other exception is a
    bug: the thread stops, liveness fails and Kubernetes restarts the pod, so it can't hide."""

    def __init__(
        self,
        consumer: Consumer,
        handler: Handler,
        backoff: float = 5.0,
        rewind: Any = _rewind,
    ) -> None:
        self._consumer = consumer
        self._handler = handler
        self._backoff = backoff
        self._rewind = rewind
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="consume", daemon=True)
        self.last_poll = time.monotonic()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)
        self._consumer.close()

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                self.once()
        except Exception:
            # logged once, then the thread ends: liveness sees it and Kubernetes restarts the pod
            log.exception("the consumer loop stopped on an unexpected error")

    def once(self) -> None:
        try:
            self._handler.look_if_due(datetime.now(UTC))  # 9.10: a look whose wait is over
        except Retry as e:
            log.warning("will start this look again in %.0f s: %s", self._backoff, e)
            self._stop.wait(self._backoff)
        message = self._consumer.poll(1.0)
        self.last_poll = time.monotonic()
        if message is None:
            return
        if message.error():
            # librdkafka reports passing trouble (a broker restarting) here and keeps going on its own
            log.warning("Kafka: %s", message.error())
            return
        try:
            self._handler.handle(message.value())
        except Retry as e:
            log.warning("will read this alert again in %.0f s: %s", self._backoff, e)
            self._rewind(self._consumer, message)
            self._stop.wait(self._backoff)
            return
        self._consumer.commit(message=message, asynchronous=False)
