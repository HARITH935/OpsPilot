"""The incident history API (12.2a), run straight through the schema: real store + checkpoints (in memory), no HTTP.
One test goes over real HTTP too (test_app.py)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_investigation import FakeTools

from app import state as model
from app.graph import build_graph, config, current, run_alert, serializer
from app.graphql_api import MAX_ALIASES, MAX_DEPTH, MAX_TOKENS, Context, load_state, schema
from app.health import Health, HealthUnavailable, LinkRow, ServiceRow
from app.store import MemoryStore


@dataclass
class World:
    store: MemoryStore
    graph: Any
    state_reads: list[str] = field(default_factory=list)
    health: Any = None

    def context(self) -> Context:
        def read(incident_id: str) -> model.IncidentState | None:
            self.state_reads.append(incident_id)  # which checkpoints a query really opened
            return load_state(self.graph, incident_id)

        return Context(store=self.store, load_state=read, health=self.health)

    def run(self, query: str, **variables: Any) -> dict[str, Any]:
        result = asyncio.run(schema.execute(query, variable_values=variables or None, context_value=self.context()))
        return {"data": result.data, "errors": [e.message for e in result.errors or []]}


def add(world: World, event_id: str, service: str, minutes: int, *, tools: FakeTools | None = None) -> str:
    """One incident, opened by an alert `minutes` after T0 (more than 5 min apart = separate incidents)."""
    alert = make_alert(event_id, service, ("error_share_5xx",), at=timedelta(minutes=minutes))
    incident_id, _ = world.store.assign(alert)
    state = run_alert(world.graph, incident_id, alert, tools)
    world.store.record(state, T0 + timedelta(minutes=minutes, seconds=30))
    return incident_id


@pytest.fixture
def world() -> World:
    w = World(MemoryStore(), build_graph(InMemorySaver(serde=serializer())))
    add(w, "e1", "payment-service", 0)
    add(w, "e2", "order-service", 10, tools=FakeTools())
    add(w, "e3", "api-gateway", 20)
    return w


FIELDS = (
    "{ edges { cursor node { id service services severity status startedAt mttrSeconds } } "
    "pageInfo { hasNextPage endCursor } }"
)


def lst(args: str = "") -> str:
    return "{ incidents" + (f"({args})" if args else "") + " " + FIELDS + " }"


def ids(result: dict[str, Any]) -> list[str]:
    return [e["node"]["id"] for e in result["data"]["incidents"]["edges"]]


# ── The list: newest first, filters, cursor pages ───────────────────────────────────────────────────────────────────
def test_the_list_is_newest_first_and_carries_the_summary(world: World) -> None:
    result = world.run(lst())
    assert result["errors"] == []
    assert ids(result) == ["det-e3", "det-e2", "det-e1"]
    first = result["data"]["incidents"]["edges"][0]["node"]
    assert first["service"] == "api-gateway" and first["services"] == ["api-gateway"]
    assert first["severity"] == "SEV1" and first["status"] == "OPEN"
    assert first["mttrSeconds"] is None  # not resolved yet: no time to recover
    assert world.state_reads == []  # a list opens no checkpoint at all


def test_filters_narrow_the_list(world: World) -> None:
    assert ids(world.run(lst('filter: {service: "order-service"}'))) == ["det-e2"]
    assert ids(world.run(lst("filter: {status: INVESTIGATING}"))) == ["det-e2"]  # the one that was investigated
    assert ids(world.run(lst("filter: {severity: SEV3}"))) == []
    since = (T0 + timedelta(minutes=5)).isoformat()
    until = (T0 + timedelta(minutes=15)).isoformat()
    assert ids(world.run(lst(f'filter: {{from: "{since}", to: "{until}"}}'))) == ["det-e2"]


def test_mttr_is_from_the_first_alert_to_resolved(world: World) -> None:
    state = current(world.graph, "det-e1").model_copy(update={"status": "resolved"})
    world.store.record(state, T0 + timedelta(minutes=7))
    node = world.run('{ incident(id: "det-e1") { status resolvedAt mttrSeconds } }')["data"]["incident"]
    assert node["status"] == "RESOLVED" and node["mttrSeconds"] == 420.0


def test_an_alarm_that_joins_an_incident_moves_its_last_alarm_not_its_start(world: World) -> None:
    """How the Chaos Lab finds the incident a fault raised, also when the shop had alarmed just before (12.7)."""
    assert add(world, "e4", "order-service", 23) == "det-e3"  # 3 minutes after det-e3's alarm: the same incident
    result = world.run("{ incidents(first: 1) { edges { node { id startedAt lastAlertAt } } } }")
    assert result["errors"] == []
    node = result["data"]["incidents"]["edges"][0]["node"]
    assert node["startedAt"] == (T0 + timedelta(minutes=20)).isoformat()
    assert node["lastAlertAt"] == (T0 + timedelta(minutes=23)).isoformat()


def test_pages_follow_the_cursor_without_repeating_or_skipping(world: World) -> None:
    page1 = world.run(lst("first: 2"))
    assert ids(page1) == ["det-e3", "det-e2"]
    info = page1["data"]["incidents"]["pageInfo"]
    assert info["hasNextPage"] is True
    page2 = world.run(lst(f'first: 2, after: "{info["endCursor"]}"'))
    assert ids(page2) == ["det-e1"]
    assert page2["data"]["incidents"]["pageInfo"] == {"hasNextPage": False, "endCursor": ids_cursor(page2)}


def ids_cursor(result: dict[str, Any]) -> str:
    return result["data"]["incidents"]["edges"][-1]["cursor"]


def test_an_incident_that_arrives_between_pages_does_not_shift_them(world: World) -> None:
    page1 = world.run(lst("first: 1"))
    cursor = page1["data"]["incidents"]["pageInfo"]["endCursor"]
    add(world, "e4", "payment-service", 30)  # newer than everything: an offset would now repeat det-e3
    assert ids(world.run(lst(f'first: 5, after: "{cursor}"'))) == ["det-e2", "det-e1"]


def test_a_bad_page_size_or_cursor_is_refused_in_plain_words(world: World) -> None:
    assert world.run(lst("first: 51"))["errors"] == ["first must be between 1 and 50"]
    assert world.run(lst("first: 0"))["errors"] == ["first must be between 1 and 50"]
    assert world.run(lst('after: "not-a-cursor"'))["errors"] == ["invalid cursor"]


# ── The details: from the checkpoint, only when asked, once per incident ────────────────────────────────────────────
DETAILS = """
{ incident(id: "det-e2") {
    blastRadius rootCandidates
    evidence { source summary query dataRef timestamp }
    logs: evidence(source: LOGS) { source }
    timeline { step summary }
    hypotheses { id }
    plan { action }
    postmortem
} }"""


def test_the_details_come_from_the_checkpoint(world: World) -> None:
    result = world.run(DETAILS)
    assert result["errors"] == []
    node = result["data"]["incident"]
    assert node["rootCandidates"] == ["order-service"]
    assert {e["source"] for e in node["evidence"]} == {"METRICS", "LOGS", "TRACES", "K8S", "CHANGES"}
    assert all(e["query"] and e["dataRef"] for e in node["evidence"])
    assert {e["source"] for e in node["logs"]} == {"LOGS"}  # the source argument filters
    assert node["timeline"][0]["step"] == "triage"
    assert node["hypotheses"] == [] and node["plan"] is None  # nothing from the LLM in this run
    assert node["postmortem"] is None  # nothing carried out: no postmortem (10.5)


def test_a_postmortem_is_there_once_written(world: World) -> None:
    world.graph.update_state(config("det-e2"), {"postmortem": "# Postmortem: incident det-e2\n"}, as_node="postmortem")
    node = world.run('{ incident(id: "det-e2") { postmortem } }')
    assert node == {"data": {"incident": {"postmortem": "# Postmortem: incident det-e2\n"}}, "errors": []}


def test_one_incident_asked_in_many_fields_is_read_once(world: World) -> None:
    world.run(DETAILS)
    assert world.state_reads == ["det-e2"]


def test_a_page_of_incidents_reads_each_checkpoint_once(world: World) -> None:
    world.run("{ incidents { edges { node { timeline { step } blastRadius } } } }")
    assert sorted(world.state_reads) == ["det-e1", "det-e2", "det-e3"]


def test_an_incident_without_a_checkpoint_answers_empty_lists(world: World) -> None:
    other = World(
        world.store, build_graph(InMemorySaver(serde=serializer()))
    )  # the rows survive, the checkpoints don't
    node = other.run('{ incident(id: "det-e1") { evidence { summary } timeline { step } plan { action } } }')
    assert node["errors"] == []
    assert node["data"]["incident"] == {"evidence": [], "timeline": [], "plan": None}


def test_an_unknown_incident_is_null_not_an_error(world: World) -> None:
    assert world.run('{ incident(id: "nope") { id } }') == {"data": {"incident": None}, "errors": []}


def test_the_tools_raw_answers_are_not_in_the_schema(world: World) -> None:
    # Evidence.detail holds whatever a service printed; the public API shows the summary and the query only
    result = world.run('{ incident(id: "det-e2") { evidence { detail } } }')
    assert result["data"] is None
    assert "detail" in result["errors"][0]
    assert "detail" not in schema.as_str().split("type Evidence")[1].split("}")[0]


# ── Read-only, and guarded ──────────────────────────────────────────────────────────────────────────────────────────
def test_there_is_no_way_to_write(world: World) -> None:
    sdl = schema.as_str()
    assert "type Mutation" not in sdl and "type Subscription" not in sdl
    assert world.run("mutation { incidents { __typename } }")["data"] is None


def test_the_deepest_query_the_schema_allows_is_inside_the_depth_limit() -> None:
    # The schema has no type that contains itself, so no query can go deeper than 5 levels: the limit (6, and ignoring
    # introspection by Strawberry's own rule) is the guard for the day a recursive type is added. This pins both.
    w = World(MemoryStore(), build_graph(InMemorySaver(serde=serializer())))
    deepest = "{ incidents { edges { node { evidence { source summary } } } } }"
    assert w.run(deepest)["errors"] == []
    assert MAX_DEPTH == 6


def test_too_many_aliases_are_refused(world: World) -> None:
    ok = " ".join(f'a{i}: incident(id: "det-e1") {{ id }}' for i in range(MAX_ALIASES))
    assert world.run("{ " + ok + " }")["errors"] == []
    many = " ".join(f'a{i}: incident(id: "det-e1") {{ id }}' for i in range(MAX_ALIASES + 1))
    errors = world.run("{ " + many + " }")["errors"]
    assert errors and "alias" in errors[0].lower()


def test_too_long_a_query_is_refused(world: World) -> None:
    long = (
        "{ "
        + " ".join(f'a{i}: incident(id: "det-e1") {{ id }}' for i in range(MAX_ALIASES))
        + " # "
        + "x " * MAX_TOKENS
        + "\n }"
    )
    assert world.run(long)["errors"] == []  # a comment is not a token
    padded = "{ " + " ".join(f'incident(id: "{i}") {{ id }}' for i in range(MAX_TOKENS // 4)) + " }"
    errors = world.run(padded)["errors"]
    assert errors and "token" in errors[0].lower()


def test_an_unexpected_failure_is_masked(world: World) -> None:
    def boom(*_: Any) -> Any:
        raise RuntimeError("password=hunter2 at postgres://internal:5432")

    world.store.list_incidents = boom  # type: ignore[method-assign]
    errors = world.run(lst())["errors"]
    assert errors == ["Unexpected error."]
    assert "hunter2" not in json.dumps(errors)


# ── Live health ─────────────────────────────────────────────────────────────────────────────────────────────────────
class FakeHealth:
    def read(self) -> Health:
        return Health(
            services=[ServiceRow("order-service", 12.5, 0.02, 0.31), ServiceRow("payment-service", None, None, None)],
            links=[LinkRow("api-gateway", "order-service", 900)],
        )


class DownHealth:
    def read(self) -> Health:
        raise HealthUnavailable("service health is unavailable (ToolError)")


HEALTH = "{ serviceHealth { name requestsPerSecond errorShare p95Seconds } serviceLinks { caller callee calls } }"


def test_health_is_passed_on_with_no_data_as_null_not_zero(world: World) -> None:
    world.health = FakeHealth()
    data = world.run(HEALTH)["data"]
    assert data["serviceHealth"][0] == {
        "name": "order-service",
        "requestsPerSecond": 12.5,
        "errorShare": 0.02,
        "p95Seconds": 0.31,
    }
    assert data["serviceHealth"][1] == {
        "name": "payment-service",
        "requestsPerSecond": None,
        "errorShare": None,
        "p95Seconds": None,
    }
    assert data["serviceLinks"] == [{"caller": "api-gateway", "callee": "order-service", "calls": 900}]


def test_health_down_says_so_without_naming_an_address(world: World) -> None:
    world.health = DownHealth()
    assert world.run(HEALTH)["errors"][0] == "service health is unavailable (ToolError)"


def test_health_without_prometheus_configured_says_so(world: World) -> None:
    world.health = None
    assert "not available here" in world.run("{ serviceLinks { caller } }")["errors"][0]
