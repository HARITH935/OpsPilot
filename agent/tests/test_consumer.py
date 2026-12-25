from __future__ import annotations

import json
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from conftest import T0, graded_lines, raw_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_investigation import FakeTools

from app.consumer import ConsumerLoop, Handler, Retry
from app.graph import build_graph, current, serializer
from app.store import MemoryStore
from app.timeline import PublishError


@dataclass
class FakePublisher:
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    down: bool = False

    def publish(self, key: str, value: bytes) -> None:
        if self.down:
            raise PublishError("no broker")
        self.sent.append((key, json.loads(value)))


class DatabaseAway(Exception):
    pass


class FlakyStore(MemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.away = False

    def assign(self, alert):  # type: ignore[no-untyped-def]
        if self.away:
            raise DatabaseAway("connection refused")
        return super().assign(alert)

    def record(self, state, at):  # type: ignore[no-untyped-def]
        if self.away:
            raise DatabaseAway("connection refused")
        super().record(state, at)


def make_handler(store: MemoryStore | None = None, publisher: FakePublisher | None = None) -> Handler:
    return Handler(
        store=store or MemoryStore(),
        graph=build_graph(InMemorySaver(serde=serializer())),
        publisher=publisher or FakePublisher(),
        transient=(DatabaseAway,),
    )


def message(
    event_id: str, service: str = "order-service", features: tuple[str, ...] = ("cpu_cores",), seconds: int = 0
) -> bytes:
    return json.dumps(raw_alert(event_id, service, features, T0 + timedelta(seconds=seconds))).encode()


def test_a_new_alert_opens_an_incident_and_publishes_its_step() -> None:
    publisher = FakePublisher()
    handler = make_handler(publisher=publisher)
    assert handler.handle(message("e1", "payment-service", ("error_share_5xx",))) == "new_incident"
    [(key, event)] = publisher.sent
    assert key == "det-e1"  # keyed by incident: its steps stay in order on one partition
    assert event["eventType"] == "AgentStepCompleted"
    assert event["aggregateId"] == "det-e1"
    assert event["payload"]["step"] == "triage"
    assert event["payload"]["severity"] == "SEV1"
    assert event["payload"]["affectedServices"] == ["payment-service"]
    assert handler.counters.alerts["new_incident"] == 1


def test_a_joining_alert_publishes_only_its_own_step() -> None:
    publisher = FakePublisher()
    handler = make_handler(publisher=publisher)
    handler.handle(message("e1", "order-service"))
    assert handler.handle(message("e2", "api-gateway", ("latency_p95_s",), seconds=30)) == "joined"
    assert len(publisher.sent) == 2
    assert publisher.sent[1][1]["payload"]["affectedServices"] == ["order-service", "api-gateway"]
    assert publisher.sent[1][1]["payload"]["stepCount"] == 2


def test_a_redelivered_alert_is_a_duplicate_and_publishes_nothing() -> None:
    publisher = FakePublisher()
    handler = make_handler(publisher=publisher)
    handler.handle(message("e1"))
    assert handler.handle(message("e1")) == "duplicate"
    assert len(publisher.sent) == 1


def test_every_alert_writes_the_incidents_summary_row() -> None:
    store = MemoryStore()
    handler = make_handler(store=store)
    handler.handle(message("e1", "order-service", ("error_share_5xx",)))
    handler.handle(message("e2", "api-gateway", seconds=20))  # joins: the row follows the state
    row = store.get_summary("det-e1")
    assert row is not None
    assert (row.status, row.severity, row.services) == ("open", "SEV1", ["order-service", "api-gateway"])
    assert row.started_at == T0 and row.last_alert_at == T0 + timedelta(seconds=20)


def test_a_redelivery_repairs_a_row_that_a_crash_left_unfilled() -> None:
    store = MemoryStore()
    handler = make_handler(store=store)
    handler.handle(message("e1", "order-service", ("error_share_5xx",)))
    store.facts.pop("det-e1")  # the pod died between the graph and the row's write: the row is only what assign made
    store.stamps.pop("det-e1")
    row = store.get_summary("det-e1")
    assert row is not None and row.severity is None
    assert handler.handle(message("e1", "order-service", ("error_share_5xx",))) == "duplicate"  # Kafka redelivers
    row = store.get_summary("det-e1")
    assert row is not None and row.severity == "SEV1"  # the duplicate path rewrote it from the checkpoint


@pytest.mark.parametrize(
    "value",
    [
        b"",
        b"not json",
        b'{"eventType": "OrderCreated"}',
        json.dumps({**raw_alert("x", "s", (), T0), "eventType": "Other"}).encode(),
        None,
    ],
)
def test_a_message_that_is_not_an_alert_is_skipped_and_counted(value: bytes | None) -> None:
    handler = make_handler()
    assert handler.handle(value) == "invalid"
    assert handler.counters.alerts["invalid"] == 1


def test_an_unknown_extra_field_from_a_newer_detector_is_ignored() -> None:
    raw = raw_alert("e1", "order-service", ("cpu_cores",), T0)
    raw["payload"]["newField"] = 1  # type: ignore[index]
    raw["somethingElse"] = "x"
    assert make_handler().handle(json.dumps(raw).encode()) == "new_incident"


def test_kafka_away_loses_the_notification_not_the_incident() -> None:
    publisher = FakePublisher(down=True)
    handler = make_handler(publisher=publisher)
    assert handler.handle(message("e1")) == "new_incident"
    assert handler.counters.publish_failures == 1
    assert current(handler.graph, "det-e1").severity == "SEV3"


def test_the_database_away_asks_for_a_retry_and_changes_nothing() -> None:
    store = FlakyStore()
    handler = make_handler(store=store)
    store.away = True
    with pytest.raises(Retry):
        handler.handle(message("e1"))
    assert handler.counters.retries == 1
    assert sum(handler.counters.alerts.values()) == 0
    store.away = False
    assert handler.handle(message("e1")) == "new_incident"  # the retry then goes through normally


def in_time_order(lines: list[bytes]) -> list[bytes]:
    """The order a live agent sees: the detector publishes as it alarms. (Read back from the start, Kafka hands them
    over partition by partition instead: see the README's known gaps.)"""
    return sorted(lines, key=lambda line: json.loads(line)["occurredAt"])


def test_the_graded_run_c04_c06_becomes_four_incidents_not_22() -> None:
    """The 22 real alerts of one cluster in 8.5's graded run (C04, C05, C06, about 20 min apart): the alarms of each
    fault and its after-effects are gathered."""
    handler = make_handler()
    outcomes = [handler.handle(line) for line in in_time_order(graded_lines("C04-C06"))]
    assert outcomes.count("new_incident") == 4
    assert outcomes.count("joined") == 18
    biggest = max((current(handler.graph, i) for i in handler.store.incidents), key=lambda s: len(s.alerts))  # type: ignore[attr-defined]
    assert len(biggest.alerts) == 11  # C05 (order-service's 30 % 500s) and its after-effects
    assert biggest.severity == "SEV1"
    assert biggest.affected_services == ["order-service", "api-gateway", "payment-service"]


def test_the_whole_graded_run_becomes_18_incidents_not_50() -> None:
    """All four clusters' 50 real alerts (each cluster is its own lab, so its own agent): the number in the README."""
    total = 0
    for cluster in ["C01-C03", "C04-C06", "C07-C09", "C10-C12"]:
        handler = make_handler()
        for line in in_time_order(graded_lines(cluster)):
            handler.handle(line)
        total += len(handler.store.incidents)  # type: ignore[attr-defined]
    assert total == 18


@pytest.mark.parametrize("cluster", ["C01-C03", "C04-C06", "C07-C09", "C10-C12"])
def test_in_time_order_no_two_incidents_are_within_five_minutes(cluster: str) -> None:
    handler = make_handler()
    for line in in_time_order(graded_lines(cluster)):
        handler.handle(line)
    spans = sorted(handler.store.incidents.values())  # type: ignore[attr-defined]
    for (_, last), (first, _) in zip(spans, spans[1:], strict=False):
        assert first - last > timedelta(minutes=5)


@pytest.mark.parametrize("cluster", ["C01-C03", "C04-C06", "C07-C09", "C10-C12"])
def test_every_real_alert_of_the_graded_run_is_understood(cluster: str) -> None:
    handler = make_handler()
    for line in graded_lines(cluster):
        assert handler.handle(line) in ("new_incident", "joined")
    for line in graded_lines(cluster):  # Kafka hands all of them over again (a rewound group): nothing new
        assert handler.handle(line) == "duplicate"


# ── The loop ──────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class FakeMessage:
    payload: bytes | None
    offset_: int
    err: object = None

    def error(self) -> object:
        return self.err

    def value(self) -> bytes | None:
        return self.payload

    def topic(self) -> str:
        return "opspilot.incidents"

    def partition(self) -> int:
        return 0

    def offset(self) -> int:
        return self.offset_


@dataclass
class FakeConsumer:
    messages: list[FakeMessage]
    position: int = 0
    committed: list[int] = field(default_factory=list)
    closed: bool = False

    def poll(self, timeout: float) -> FakeMessage | None:
        if self.position >= len(self.messages):
            time.sleep(0.01)
            return None
        m = self.messages[self.position]
        self.position += 1
        return m

    def commit(self, message: FakeMessage, asynchronous: bool) -> None:
        assert asynchronous is False  # wait for Kafka's answer before taking the next message
        self.committed.append(message.offset())

    def seek(self, partition: Any) -> None:
        raise AssertionError("the loop rewinds through its rewind function")

    def close(self) -> None:
        self.closed = True


def rewind_fake(consumer: FakeConsumer, message: FakeMessage) -> None:
    consumer.position = message.offset()


def test_the_offset_is_committed_after_each_handled_message() -> None:
    consumer = FakeConsumer([FakeMessage(message("e1"), 0), FakeMessage(b"junk", 1), FakeMessage(message("e1"), 2)])
    loop = ConsumerLoop(consumer, make_handler(), rewind=rewind_fake)
    for _ in range(3):
        loop.once()
    assert consumer.committed == [0, 1, 2]  # an incident, a skipped junk message, a duplicate: all done with


def test_a_kafka_error_is_logged_and_nothing_is_committed() -> None:
    consumer = FakeConsumer([FakeMessage(None, 0, err="broker transport failure")])
    handler = make_handler()
    ConsumerLoop(consumer, handler, rewind=rewind_fake).once()
    assert consumer.committed == []
    assert sum(handler.counters.alerts.values()) == 0


def test_a_retry_reads_the_same_message_again_after_the_backoff() -> None:
    store = FlakyStore()
    consumer = FakeConsumer([FakeMessage(message("e1"), 0)])
    loop = ConsumerLoop(consumer, make_handler(store=store), backoff=0.01, rewind=rewind_fake)
    store.away = True
    loop.once()
    assert consumer.committed == [] and consumer.position == 0  # rewound, not committed
    store.away = False
    loop.once()
    assert consumer.committed == [0]


def test_a_bug_stops_the_loop_so_liveness_fails() -> None:
    class Broken(MemoryStore):
        def assign(self, alert):  # type: ignore[no-untyped-def]
            raise KeyError("a bug")

    consumer = FakeConsumer([FakeMessage(message("e1"), 0)])
    loop = ConsumerLoop(consumer, make_handler(store=Broken()), rewind=rewind_fake)
    loop.start()
    deadline = time.monotonic() + 5
    while loop.alive and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not loop.alive
    assert consumer.committed == []


def test_an_answer_waits_for_the_incidents_run_and_gives_up_after_a_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    """10.2: the consumer's alert and an admin's answer write the same checkpoint, so one run at a time per incident;
    an answer that can't get its turn says so (409) instead of hanging past the gateway's timeout."""
    import app.consumer
    from app.consumer import DecisionRefused

    handler = make_handler()
    handler.handle(message("e1"))
    monkeypatch.setattr(app.consumer, "DECIDE_WAIT", 0.05)
    with handler._lock("det-e1"):  # an alert's run is under way
        with pytest.raises(DecisionRefused) as busy:
            handler.decide("det-e1", "approved", "x", "admin")
    assert busy.value.reason == "busy"
    with pytest.raises(DecisionRefused) as not_waiting:  # its turn has come, but nothing waits
        handler.decide("det-e1", "approved", "x", "admin")
    assert not_waiting.value.reason == "not_waiting"
    with pytest.raises(DecisionRefused) as unknown:
        handler.decide("no-such-incident", "approved", "x", "admin")
    assert unknown.value.reason == "not_found"


# ── The first look waits (9.10, ADR 0039 addendum 1) ─────────────────────────────────────────────────────────────────
SETTLE = timedelta(minutes=3)


def waiting_handler(tools: FakeTools, store: MemoryStore | None = None, graph: Any = None) -> Handler:
    handler = make_handler(store=store)
    handler.graph = graph or handler.graph
    handler.tools, handler.settle = (lambda: nullcontext(tools)), SETTLE
    return handler


def looks_at(tools: FakeTools) -> list[str]:
    return [a["end"] for _, t, a in tools.calls if t == "service_dependencies"]


def test_the_first_look_waits_and_then_covers_every_service_that_alarmed() -> None:
    tools = FakeTools()
    handler = waiting_handler(tools)
    handler.handle(message("e1", "inventory-service"))
    handler.handle(message("e2", "payment-service", seconds=60))
    assert looks_at(tools) == [] and handler.look_if_due(T0 + timedelta(seconds=179)) is None

    assert handler.look_if_due(T0 + SETTLE) == "det-e1"
    assert looks_at(tools) == ["2026-12-14T09:03:00Z"]  # the wait's end, not the clock: a replay asks the same
    state = current(handler.graph, "det-e1")
    assert state.looks == 1 and {"inventory-service", "payment-service"} <= set(state.investigated)
    assert [e.step for e in state.timeline][:3] == ["triage", "triage", "triage"]
    assert state.timeline[2].summary.startswith("3 min after the first alarm: time to look (2 alerts")
    assert handler.look_if_due(T0 + timedelta(hours=1)) is None and len(looks_at(tools)) == 1  # once


def test_after_the_first_look_a_new_service_is_looked_at_at_once() -> None:
    tools = FakeTools()
    handler = waiting_handler(tools)
    handler.handle(message("e1", "api-gateway"))
    handler.look_if_due(T0 + SETTLE)
    handler.handle(message("e2", "payment-service", seconds=240))
    assert looks_at(tools) == ["2026-12-14T09:03:00Z", "2026-12-14T09:04:00Z"]


def test_an_alarm_that_started_no_look_gets_one_five_minutes_after_the_last_look() -> None:
    """C07 in the sixth graded run (ADR 0039 addendum 4): false alarms opened the incident, the fault alarmed 90 s after
    look 2, no alarm followed, and nobody looked during the fault."""
    tools = FakeTools()
    handler = waiting_handler(tools)
    handler.handle(message("e1", "api-gateway"))
    handler.look_if_due(T0 + SETTLE)
    handler.handle(message("e2", "payment-service", seconds=240))  # look 2, at once: a new service
    assert handler._due == {}  # nothing has alarmed since
    handler.handle(message("e3", "payment-service", seconds=330))
    assert len(looks_at(tools)) == 2 and handler.look_if_due(T0 + timedelta(seconds=539)) is None

    assert handler.look_if_due(T0 + timedelta(minutes=9)) == "det-e1"
    assert looks_at(tools)[2:] == ["2026-12-14T09:09:00Z"]
    state = current(handler.graph, "det-e1")
    assert state.looks == 3 and state.look_cause == "alarms_went_on"
    told = [e.summary for e in state.timeline if e.step in ("triage", "dependency_analysis")][-2:]
    assert told[0].startswith("5 min after look 2, with an alarm since: time to look (3 alerts")
    assert told[1].startswith("look 3, because an alarm came after look 2, and 5 min have passed since its moment:")

    handler.handle(message("e4", "payment-service", seconds=600))  # three looks are the most
    assert handler._due == {} and handler.look_if_due(T0 + timedelta(hours=1)) is None


def test_an_alarm_that_starts_a_look_itself_ends_the_wait() -> None:
    tools = FakeTools()
    handler = waiting_handler(tools)
    handler.handle(message("e1", "api-gateway"))
    handler.look_if_due(T0 + SETTLE)
    handler.handle(message("e2", "api-gateway", seconds=200))
    assert handler._due == {"det-e1": T0 + timedelta(minutes=8)}
    handler.handle(message("e3", "api-gateway", seconds=490))  # past the 5 minutes: 9.7's look
    assert looks_at(tools) == ["2026-12-14T09:03:00Z", "2026-12-14T09:08:10Z"] and handler._due == {}


def test_without_a_wait_only_alarms_start_looks() -> None:
    tools = FakeTools()
    handler = waiting_handler(tools)
    handler.settle = timedelta(0)  # the k8s workflow's setting
    handler.handle(message("e1", "api-gateway"))
    handler.handle(message("e2", "api-gateway", seconds=60))
    assert handler._due == {} and handler.look_if_due(T0 + timedelta(hours=1)) is None and len(looks_at(tools)) == 1


def test_no_look_starts_by_the_clock_while_an_approved_plan_is_carried_out(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = FakeTools()
    handler = waiting_handler(tools)
    handler.handle(message("e1", "api-gateway"))
    handler.look_if_due(T0 + SETTLE)
    handler.handle(message("e2", "api-gateway", seconds=200))
    monkeypatch.setattr("app.consumer.remediating", lambda state: "verify_recovery")
    handler.look_if_due(T0 + timedelta(minutes=8))
    assert len(looks_at(tools)) == 1 and handler._due == {}


def test_a_new_pod_finds_a_later_look_too_but_not_an_old_one() -> None:
    store, tools = MemoryStore(), FakeTools()
    first = waiting_handler(tools, store)
    first.handle(message("e1", "api-gateway"))
    first.look_if_due(T0 + SETTLE)
    first.handle(message("e2", "api-gateway", seconds=200))
    late = waiting_handler(tools, store, first.graph)
    assert late.look_if_due(T0 + timedelta(hours=2)) is None and len(looks_at(tools)) == 1
    second = waiting_handler(tools, store, first.graph)
    assert second.look_if_due(T0 + timedelta(minutes=8)) == "det-e1" and len(looks_at(tools)) == 2


def test_a_new_pod_finds_the_looks_that_were_still_waiting() -> None:
    store, tools = MemoryStore(), FakeTools()
    first = waiting_handler(tools, store)
    first.handle(message("e1"))
    second = waiting_handler(tools, store, first.graph)  # the pod was replaced: nothing in memory
    assert second.look_if_due(T0 + SETTLE) == "det-e1" and len(looks_at(tools)) == 1


def test_a_look_the_database_refused_is_tried_again() -> None:
    store, tools = FlakyStore(), FakeTools()
    handler = waiting_handler(tools, store)
    handler.handle(message("e1"))
    handler.look_if_due(T0)  # reads what an earlier pod left
    store.away = True
    with pytest.raises(Retry):
        handler.look_if_due(T0 + SETTLE)
    store.away = False
    handler.look_if_due(T0 + SETTLE)
    assert handler._due == {}


def test_the_loop_starts_a_due_look_between_messages() -> None:
    tools = FakeTools()
    loop = ConsumerLoop(FakeConsumer([FakeMessage(message("e1"), 0)]), waiting_handler(tools), rewind=rewind_fake)
    loop.once()
    assert looks_at(tools) == []
    loop.once()  # T0 is long ago: due
    assert looks_at(tools) == ["2026-12-14T09:03:00Z"]
