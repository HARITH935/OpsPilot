"""AgentStepCompleted on opspilot.timeline (Part B §B2.2): one event per finished step, for the dashboard (Phase 12)
and for the graded run to read back (9.6).

Best effort: the checkpoint is the record of what happened. If Kafka is away the event is lost and counted, the
incident is not. (An outbox, as the Java services have, would make it certain; not worth it for a notification.)
"""

from __future__ import annotations

import logging
import math
import re
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.state import IncidentState, Severity, TimelineEntry


class _Camel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class AgentStepCompleted(_Camel):
    incident_id: str
    step: str
    summary: str
    at: datetime
    severity: Severity | None
    status: str
    affected_services: list[str]
    step_count: int


class StepEnvelope(_Camel):
    """The same envelope every event travels in (§B2.1)."""

    event_id: str
    event_type: Literal["AgentStepCompleted"] = "AgentStepCompleted"
    aggregate_id: str  # the incident; also the Kafka key, so one incident's steps stay in order
    occurred_at: datetime
    trace_id: str | None = None
    version: int = 1
    payload: AgentStepCompleted

    def to_json(self) -> bytes:
        return self.model_dump_json(by_alias=True).encode()


def step_event(state: IncidentState, entry: TimelineEntry) -> StepEnvelope:
    return StepEnvelope(
        event_id=str(uuid.uuid4()),
        aggregate_id=state.incident_id,
        occurred_at=entry.at,
        payload=AgentStepCompleted(
            incident_id=state.incident_id,
            step=entry.step,
            summary=entry.summary,
            at=entry.at,
            severity=state.severity,
            status=state.status,
            affected_services=state.affected_services,
            step_count=state.step_count,
        ),
    )


class PublishError(Exception):
    """An event didn't reach Kafka (no broker, timeout, refused)."""


class Publisher(Protocol):
    def publish(self, key: str, value: bytes) -> None:
        """Delivered (stored by the broker) when it returns; PublishError otherwise."""
        ...


class OncePerMinute(logging.Filter):
    """librdkafka repeats a failed connect a few times a second while the broker is away. The first of a kind goes
    through; the same ones are counted for `every` seconds and reported with the next (as the detector does)."""

    def __init__(self, every: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__()
        self._every = every
        self._clock = clock
        self._seen: dict[str, tuple[float, int]] = {}

    def filter(self, record: logging.LogRecord) -> bool:
        kind = re.sub(r"\d+", "#", record.getMessage())
        now = self._clock()
        passed, held = self._seen.get(kind, (-math.inf, 0))
        if now - passed < self._every:
            self._seen[kind] = (passed, held + 1)
            return False
        if held:
            record.msg, record.args = f"{record.getMessage()} (and {held} like it in the last {self._every:.0f} s)", ()
        if len(self._seen) > 1000:
            self._seen.clear()
        self._seen[kind] = (now, 0)
        return True


def kafka_logger() -> logging.Logger:
    """librdkafka's own lines through Python's logging (JSON lines like ours), with repeats held back."""
    log = logging.getLogger("agent.kafka")
    if not any(isinstance(f, OncePerMinute) for f in log.filters):
        log.addFilter(OncePerMinute())
    return log


class KafkaPublisher:
    """One event at a time, waiting for the broker's answer (a step is rare; we want to know if it got out)."""

    def __init__(self, bootstrap: str, topic: str, timeout_seconds: float = 10.0) -> None:
        from confluent_kafka import Producer  # here, so the rest of the module needs no Kafka library

        self._topic = topic
        self._wait = timeout_seconds + 5  # longer than the message's own timeout: flush returns with its verdict
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "client.id": "opspilot-agent",
                "acks": "all",  # delivered = stored by the broker, not just sent
                "enable.idempotence": True,  # librdkafka's retries can't store it twice
                "message.timeout.ms": int(timeout_seconds * 1000),
            },
            logger=kafka_logger(),
        )

    def publish(self, key: str, value: bytes) -> None:
        verdict: list[object] = []
        self._producer.produce(self._topic, key=key, value=value, on_delivery=lambda err, _msg: verdict.append(err))
        left = self._producer.flush(self._wait)
        if left or not verdict:
            raise PublishError(f"no answer from Kafka within {self._wait:.0f} s")
        if verdict[0] is not None:
            raise PublishError(str(verdict[0]))
