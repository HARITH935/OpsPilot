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
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from pydantic import ValidationError

from app.cache import Cache
from app.graph import current, has_alert, run_alert
from app.llm import Guarded
from app.state import Alert, IncidentState
from app.store import Store
from app.timeline import Publisher, PublishError, step_event
from app.tools import Tools
from app.tracing import Tracer

log = logging.getLogger("agent")

Outcome = Literal["new_incident", "joined", "duplicate", "invalid"]


class Retry(Exception):
    """The message couldn't be handled for a reason that passes (the database is away): read it again later."""


@dataclass
class Counters:
    alerts: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(("new_incident", "joined", "duplicate", "invalid"), 0)
    )
    steps_published: int = 0
    publish_failures: int = 0
    retries: int = 0
    investigations: int = 0  # rounds of evidence gathering (9.3)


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

    def _handle(self, alert: Alert) -> Outcome:
        incident_id, created = self.store.assign(alert)
        # assign() has just made the incident's row, or moved its last alert: every cached list is already stale (a list
        # page read before this would otherwise hide the new incident for its whole TTL, the whole investigation long)
        self._changed(incident_id)
        if has_alert(self.graph, incident_id, alert.event_id):
            log.info("alert %s already in incident %s", alert.event_id, incident_id, extra={"incident_id": incident_id})
            # A redelivery: the checkpoint has the alert, but the pod may have died before the list's row was written.
            # Writing it again is harmless (same state, same row) and repairs it (ADR 0025).
            self._record(current(self.graph, incident_id), incident_id)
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
                state = run_alert(self.graph, incident_id, alert, tools, self.llm, self.tracer, progress)
        self.counters.investigations += sum(1 for e in state.timeline[before:] if e.step == "gather")
        for entry in state.timeline[before:]:
            log.info("%s: %s", entry.step, entry.summary, extra={"incident_id": incident_id})
            event = step_event(state, entry)
            try:
                self.publisher.publish(incident_id, event.to_json())
                self.counters.steps_published += 1
            except PublishError as e:
                self.counters.publish_failures += 1
                log.warning("step not published to the timeline: %s", e, extra={"incident_id": incident_id})
        return "new_incident" if created else "joined"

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
