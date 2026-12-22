"""The detector, live (step 8.4, Part B §B4, ADR 0021 decision 9 and addendum 7).

Every 15 s a Watcher asks Prometheus for the last minutes of every feature (the queries in the release's own
features.yaml), scores each service's newest windows exactly as evaluate.py did (the saved scaler, the newest-minute
score, three breaches in a row: the same functions), and publishes AnomalyDetected when a service's alarm switches on.

- **One event per alarm**, not one per 15 s while it lasts: the agent investigates an incident, not a heartbeat.
- **Stateless scoring, with catch-up:** each poll fetches enough history to score the last CATCH_UP steps again, so a
  late or missed poll loses nothing, and the 3-in-a-row is computed on data, not remembered.
- **Nothing is lost while Kafka is away:** an event that wasn't delivered waits and goes out on a later poll.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
import torch
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from opspilot_detector import dataset
from opspilot_detector import features as feature_file
from opspilot_detector.detector import Detector, Signal
from opspilot_detector.export import collect
from opspilot_detector.features import Features
from opspilot_detector.model import WINDOW, LstmAutoencoder, feature_errors
from opspilot_detector.prometheus import PrometheusError, RangeQuery
from opspilot_detector.release import Manifest, ReleaseError
from opspilot_detector.training import load_model

log = logging.getLogger("anomaly-detector")

# Seconds: the newest step looked at is this old. One scrape interval (15 s): every target has been scraped once
# since, so the step is complete. With the poll 2 s after the quarter minute and 3 breaches in a row, a fault that shows
# at once is reported 47 s after it starts (15 + 30 + 2); 30 s here made that 62 s (measured), over B's 60 s target.
DELAY = 15
CATCH_UP = 20  # steps (5 min): how far back a poll looks again for steps it hasn't seen (a slow or missed poll)
MAX_PENDING = 100  # undelivered events kept for the next poll; beyond that the oldest is dropped (and logged)


# ── The release, loaded ──────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ServiceModel:
    model: LstmAutoencoder
    scaler: dataset.Scaler
    detector: Detector


@dataclass(frozen=True)
class Release:
    version: str  # e.g. model-v1: stamped on every alert
    features: Features  # the release's own features.yaml: the questions these models were trained on
    services: dict[str, ServiceModel]


def load_release(folder: Path) -> Release:
    """An unpacked release (release.py's model-vN/), checked file by file against its manifest first."""
    manifest = Manifest.model_validate_json((folder / "manifest.json").read_text())
    for path, sha in manifest.files.items():
        file = folder / path
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != sha:
            raise ReleaseError(f"{file} is missing or not the file {manifest.version} was released with")
    features = feature_file.load(folder / "features.yaml")
    services = {}
    for service in sorted(manifest.services):
        model, scaler, detector = load_model(folder / service)
        if detector.columns != dataset.service_columns(features, service):
            raise ReleaseError(f"{service}: the model's columns are not its features.yaml's")
        services[service] = ServiceModel(model, scaler, detector)
    return Release(manifest.version, features, services)


# ── The event (Part B §B2.1 envelope, §B4 payload) ───────────────────────────────────────────────────────────────────
class _Camel(BaseModel):
    # Python names in the code, camelCase on the wire (the Java services' records read camelCase JSON)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class AnomalyDetected(_Camel):
    incident_id: str
    service: str
    score: float  # the window's score: its newest minute's mean reconstruction error
    threshold: float  # the service's alarm line
    top_signals: list[Signal]  # the 3 features furthest above their normal error, worst first
    window_start: datetime  # the window that switched the alarm on: its first step ...
    window_end: datetime  # ... and its newest step
    model_version: str


class Envelope(_Camel):
    """The wrapper every event travels in, as services/common-events' EventEnvelope."""

    event_id: str
    event_type: Literal["AnomalyDetected"] = "AnomalyDetected"
    aggregate_id: str  # the incident; also the Kafka key
    occurred_at: datetime
    trace_id: str | None = None  # no request behind it: the detector starts no trace
    version: int = 1
    payload: AnomalyDetected

    def to_json(self) -> bytes:
        return self.model_dump_json(by_alias=True).encode()


class PublishError(Exception):
    """An event didn't reach Kafka (no broker, timeout, refused)."""


class Publisher(Protocol):
    def publish(self, key: str, value: bytes) -> None:
        """Delivered (stored by the broker) when it returns; PublishError otherwise."""
        ...

    def serve(self) -> None:
        """Called every poll: lets the client hand over what it queued meanwhile (its log lines)."""
        ...


class OncePerMinute(logging.Filter):
    """librdkafka repeats itself: while the broker is away it logs a failed connect a few times a second (measured:
    60 lines in 20 s; slower retries only made it 41). The first of a kind goes through; the same ones are then counted
    for `every` seconds, and the next one through says how many were held back. An outage stays visible, not a flood."""

    def __init__(self, every: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__()
        self._every = every
        self._clock = clock
        self._seen: dict[str, tuple[float, int]] = {}  # kind of message → when one last went through, how many since

    def filter(self, record: logging.LogRecord) -> bool:
        kind = re.sub(r"\d+", "#", record.getMessage())  # "after 0ms" and "after 1ms" are the same complaint
        now = self._clock()
        passed, held = self._seen.get(kind, (-math.inf, 0))
        if now - passed < self._every:
            self._seen[kind] = (passed, held + 1)
            return False
        if held:
            record.msg, record.args = f"{record.getMessage()} (and {held} like it in the last {self._every:.0f} s)", ()
        if len(self._seen) > 1000:  # many different kinds: forget them rather than grow
            self._seen.clear()
        self._seen[kind] = (now, 0)
        return True


class KafkaPublisher:
    """Kafka through confluent-kafka (librdkafka). One event at a time, waiting for the broker's answer: an alarm is
    rare, and the poll must know whether it got out."""

    def __init__(self, bootstrap: str, topic: str, timeout_seconds: float = 10.0) -> None:
        from confluent_kafka import Producer  # here, so the rest of the module needs no Kafka library

        kafka_log = logging.getLogger("anomaly-detector.kafka")
        if not any(isinstance(f, OncePerMinute) for f in kafka_log.filters):
            kafka_log.addFilter(OncePerMinute())
        self._topic = topic
        self._wait = timeout_seconds + 5  # longer than the message's own timeout: flush returns with its verdict
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "client.id": "anomaly-detector",
                "acks": "all",  # delivered = stored by the broker, not just sent
                "enable.idempotence": True,  # librdkafka's retries can't store it twice
                "message.timeout.ms": int(timeout_seconds * 1000),  # then it gives up and reports the failure
            },
            # librdkafka's own lines ("Connect to ... failed") through Python's logging, so they are JSON lines like
            # ours, not its own format on stderr (measured: two a second while the broker was unreachable)
            logger=kafka_log,
        )

    def publish(self, key: str, value: bytes) -> None:
        verdict: list[object] = []
        self._producer.produce(self._topic, key=key, value=value, on_delivery=lambda err, _msg: verdict.append(err))
        left = self._producer.flush(self._wait)  # waits for the delivery report (it calls on_delivery)
        if left or not verdict:
            raise PublishError(f"no answer from Kafka within {self._wait:.0f} s")
        if verdict[0] is not None:
            raise PublishError(str(verdict[0]))

    def serve(self) -> None:
        self._producer.poll(0)  # hands over queued log lines (librdkafka only does that inside poll / flush)


# ── Watching ─────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class ServiceState:
    seen_until: int | None = None  # the newest step (unix seconds) already looked at
    score: float | None = None  # the newest step's score (None: a gap in its window)
    alarm: bool = False  # the alarm at the newest step
    published: int = 0  # AnomalyDetected events delivered for this service
    # Why there is no score: each column with empty cells in the newest window, and how many of its steps are empty
    # (all of them: that series has no data; a few: a short gap). Shown on /status.
    empty: dict[str, int] = field(default_factory=dict)


@dataclass
class Counters:
    polls_ok: int = 0
    polls_failed: int = 0
    last_poll_ok: float | None = None  # unix time of the last successful poll
    last_poll_seconds: float = 0.0  # how long it took: part of the time to detect
    publish_failures: int = 0
    dropped: int = 0  # events given up on because too many were waiting


@dataclass
class Watcher:
    release: Release
    prometheus: RangeQuery
    publisher: Publisher
    delay: int = DELAY
    catch_up: int = CATCH_UP
    clock: Callable[[], float] = time.time
    states: dict[str, ServiceState] = field(init=False)
    counters: Counters = field(init=False, default_factory=Counters)
    pending: deque[Envelope] = field(init=False, default_factory=deque)

    def __post_init__(self) -> None:
        self.states = {service: ServiceState() for service in self.release.services}

    @property
    def step(self) -> int:
        return self.release.features.step_seconds

    def poll(self) -> list[Envelope]:
        """One round: fetch, score every service, then deliver what is waiting. Returns the new alarms' events."""
        end = (int(self.clock()) - self.delay) // self.step * self.step
        consecutive = max(m.detector.consecutive for m in self.release.services.values())
        # Enough rows for: catch_up steps to look at, each with the alarm one step before it, each alarm with its
        # `consecutive` scores, each score with a full window behind it, and (with a `relative` rule, 8.7) each row
        # of those windows with its recent past
        history = self.release.features.history_steps
        start = end - (WINDOW - 1 + consecutive + self.catch_up + history) * self.step
        began = time.monotonic()
        try:
            table = collect(self.prometheus, self.release.features, start, end)
        except PrometheusError:
            self.counters.polls_failed += 1
            raise
        self.counters.polls_ok += 1
        self.counters.last_poll_ok = self.clock()
        values = np.array(
            [[np.nan if v is None else v for v in column] for column in table.columns.values()], dtype=np.float64
        ).T
        fetched = dataset.Segment(name="live", times=np.array(table.times), columns=list(table.columns), values=values)
        live = dataset.judged_against_recent(fetched, self.release.features)  # as in training: the history drops off
        new = []
        for service, served in self.release.services.items():
            new += self._look(service, served, live)
        self.pending.extend(new)
        while len(self.pending) > MAX_PENDING:
            lost = self.pending.popleft()
            self.counters.dropped += 1
            log.error("too many undelivered events: dropped %s's", lost.payload.service, extra={"event": lost})
        self.deliver()
        self.counters.last_poll_seconds = time.monotonic() - began
        return new

    def _look(self, service: str, served: ServiceModel, live: dataset.Segment) -> list[Envelope]:
        detector = served.detector
        # Exactly evaluate.py's scoring (evaluation.evaluate): the saved scaler, empty cells as in training, the
        # error of each window's newest steps, its mean over the features, then 3 in a row
        cut, complete = dataset.scaled_windows(live, served.scaler, self.release.features.zero_when_empty)
        scores = np.full(len(complete), np.nan)  # NaN where the window had a gap: no score, the run of breaches breaks
        errors = np.full((len(complete), len(detector.columns)), np.nan, dtype=np.float32)
        if len(cut):
            found = feature_errors(served.model, torch.from_numpy(cut), newest=detector.newest_steps).numpy()
            errors[complete] = found
            scores[complete] = found.mean(axis=1)  # float32 means, as evaluate.py takes them
        on = detector.alarms(scores)
        ends = live.times[WINDOW - 1 :]  # each window's newest step

        state = self.states[service]
        events = []
        # An alarm at step i needs the `consecutive` scores up to i, all inside the fetched rows; "switched on" also
        # needs the alarm at i - 1. So the first `consecutive` steps only serve as history.
        for i in range(detector.consecutive, len(on)):
            if state.seen_until is not None and ends[i] <= state.seen_until:
                continue  # looked at in an earlier poll
            if state.seen_until is None and i < len(on) - 1:
                continue  # just started: from now on, not the past
            # Just started with the alarm already on: it was never reported, so it counts as new (after a restart it
            # may be reported twice; the agent's triage merges alerts within 5 min)
            was_on = bool(on[i - 1]) if state.seen_until is not None else False
            if on[i] and not was_on:
                events.append(self._event(service, served, live, i, float(scores[i]), errors[i]))
        if len(ends):
            state.seen_until = int(ends[-1])
            state.score = None if math.isnan(scores[-1]) else float(scores[-1])
            state.alarm = bool(on[-1])
            columns = served.scaler.columns
            rows = dataset.read_empty_as_zero(
                dataset.columns_of(live, columns), columns, self.release.features.zero_when_empty
            )
            missing = np.isnan(rows[-WINDOW:]).sum(axis=0)
            state.empty = {column: int(n) for column, n in zip(columns, missing, strict=True) if n}
        return events

    def _event(
        self, service: str, served: ServiceModel, live: dataset.Segment, i: int, score: float, errors: np.ndarray
    ) -> Envelope:
        incident = str(uuid.uuid4())
        payload = AnomalyDetected(
            incident_id=incident,
            service=service,
            score=score,
            threshold=served.detector.threshold,
            top_signals=served.detector.top_signals(errors),
            window_start=datetime.fromtimestamp(int(live.times[i]), UTC),
            window_end=datetime.fromtimestamp(int(live.times[i + WINDOW - 1]), UTC),
            model_version=self.release.version,
        )
        event = Envelope(
            event_id=str(uuid.uuid4()),
            aggregate_id=incident,
            occurred_at=datetime.fromtimestamp(self.clock(), UTC),
            payload=payload,
        )
        log.warning(
            "anomaly in %s: score %.4f, %.1f× its line; %s",
            service,
            score,
            score / served.detector.threshold,
            ", ".join(f"{s.column.split('.', 1)[1]} {s.ratio:.1f}×" for s in payload.top_signals),
            extra={"event": event},
        )
        return event

    def deliver(self) -> None:
        """Send the waiting events, oldest first; on the first failure, stop and keep the rest for the next poll."""
        self.publisher.serve()
        while self.pending:
            event = self.pending[0]
            try:
                self.publisher.publish(event.aggregate_id, event.to_json())
            except PublishError as e:
                self.counters.publish_failures += 1
                log.error("AnomalyDetected for %s not delivered, retried next poll: %s", event.payload.service, e)
                return
            self.pending.popleft()
            self.states[event.payload.service].published += 1


# ── Prometheus' text format, for /metrics ────────────────────────────────────────────────────────────────────────────
def metrics_text(watcher: Watcher) -> str:
    """The detector's own numbers in Prometheus' exposition format (a few gauges and counters, written out by hand)."""
    lines: list[str] = []

    def family(name: str, kind: str, help_: str, samples: list[tuple[str, float]]) -> None:
        lines.append(f"# HELP {name} {help_}")
        lines.append(f"# TYPE {name} {kind}")
        lines.extend(f"{name}{labels} {_number(value)}" for labels, value in samples)

    states = watcher.states.items()
    models = watcher.release.services
    family(
        "anomaly_detector_score",
        "gauge",
        "The newest window's score (its newest minute's reconstruction error); NaN after a gap",
        [(f'{{service="{s}"}}', math.nan if st.score is None else st.score) for s, st in states],
    )
    family(
        "anomaly_detector_threshold",
        "gauge",
        "The service's alarm line",
        [(f'{{service="{s}"}}', m.detector.threshold) for s, m in models.items()],
    )
    family(
        "anomaly_detector_alarm",
        "gauge",
        "1 while the service's alarm is on (3 scores in a row over the line)",
        [(f'{{service="{s}"}}', float(st.alarm)) for s, st in states],
    )
    family(
        "anomaly_detector_alarms_total",
        "counter",
        "AnomalyDetected events delivered to Kafka",
        [(f'{{service="{s}"}}', st.published) for s, st in states],
    )
    c = watcher.counters
    family(
        "anomaly_detector_polls_total",
        "counter",
        "Polls of Prometheus, by result",
        [('{result="ok"}', c.polls_ok), ('{result="failed"}', c.polls_failed)],
    )
    family(
        "anomaly_detector_last_poll_ok_seconds",
        "gauge",
        "Unix time of the last successful poll",
        [("", c.last_poll_ok or 0.0)],
    )
    family(
        "anomaly_detector_last_poll_duration_seconds",
        "gauge",
        "How long the last successful poll took (fetch, score, deliver)",
        [("", c.last_poll_seconds)],
    )
    family(
        "anomaly_detector_publish_failures_total", "counter", "Failed deliveries to Kafka", [("", c.publish_failures)]
    )
    family("anomaly_detector_pending_events", "gauge", "Events waiting to be delivered", [("", len(watcher.pending))])
    family(
        "anomaly_detector_dropped_events_total", "counter", "Events given up on (too many waiting)", [("", c.dropped)]
    )
    family(
        "anomaly_detector_model_info",
        "gauge",
        "The model version in use",
        [(f'{{version="{watcher.release.version}"}}', 1.0)],
    )
    return "\n".join(lines) + "\n"


def _number(value: float) -> str:
    if math.isnan(value):
        return "NaN"
    return repr(float(value))
