from __future__ import annotations

import warnings
from datetime import timedelta

import pytest
from conftest import make_alert
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel

from app.graph import build_graph, current, has_alert, run_alert, serializer


@pytest.fixture
def graph():  # type: ignore[no-untyped-def]
    return build_graph(InMemorySaver(serde=serializer()))


def test_a_first_alert_is_triaged(graph) -> None:  # type: ignore[no-untyped-def]
    state = run_alert(graph, "inc", make_alert("e1", "payment-service", ("restarts", "memory_bytes")))
    assert state.severity == "SEV2"
    assert state.affected_services == ["payment-service"]
    assert state.alert["eventId"] == "e1"  # §B5.1's `alert`: the first one, as it came
    assert state.step_count == 1
    assert [(e.step, e.summary) for e in state.timeline] == [
        ("triage", "SEV2: payment-service alarmed (restarts, memory_bytes)")
    ]


def test_a_joining_alert_is_added_and_triage_looks_at_all_of_them(graph) -> None:  # type: ignore[no-untyped-def]
    run_alert(graph, "inc", make_alert("e1", "order-service", ("cpu_cores",)))
    state = run_alert(graph, "inc", make_alert("e2", "api-gateway", ("breakers_open",), at=timedelta(seconds=1)))
    assert [a.event_id for a in state.alerts] == ["e1", "e2"]
    assert state.severity == "SEV1"  # raised by the gateway's open breaker
    assert state.affected_services == ["order-service", "api-gateway"]
    assert state.alert["eventId"] == "e1"
    assert state.step_count == 2
    assert (
        state.timeline[-1].summary
        == "api-gateway alarmed too (2 alerts); now SEV1, services: order-service, api-gateway"
    )


def test_the_same_alert_twice_counts_once(graph) -> None:  # type: ignore[no-untyped-def]
    alert = make_alert("e1")
    run_alert(graph, "inc", alert)
    assert has_alert(graph, "inc", "e1")
    assert not has_alert(graph, "inc", "e2")
    assert not has_alert(graph, "other", "e1")
    state = run_alert(graph, "inc", alert)  # even if it does get through: the reducer keeps one
    assert len(state.alerts) == 1


def test_incidents_are_separate_threads(graph) -> None:  # type: ignore[no-untyped-def]
    run_alert(graph, "a", make_alert("e1", "order-service"))
    run_alert(graph, "b", make_alert("e2", "payment-service", ("error_share_5xx",)))
    assert current(graph, "a").affected_services == ["order-service"]
    assert current(graph, "b").severity == "SEV1"


def test_the_state_survives_a_restart_without_warnings() -> None:
    """A new graph on the same saved checkpoints (what a restarted pod does) reads the incident back, and our classes
    load because they are on the list, not because LangGraph still lets anything through."""
    saver = InMemorySaver(serde=serializer())
    run_alert(build_graph(saver), "inc", make_alert("e1", "payment-service", ("restarts",)))
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # LangGraph warns when it loads a class nobody allowed
        state = current(build_graph(saver), "inc")
    assert state.alerts[0].payload.top_signals[0].feature == "restarts"
    assert state.timeline[0].step == "triage"


class Stranger(BaseModel):
    note: str


def test_a_class_not_on_the_list_is_not_loaded_from_a_checkpoint() -> None:
    # what anyone able to write the checkpoint table could plant: our serializer turns it back into plain data only
    data = JsonPlusSerializer().dumps_typed(Stranger(note="x"))
    loaded = serializer().loads_typed(data)
    assert not isinstance(loaded, Stranger)
