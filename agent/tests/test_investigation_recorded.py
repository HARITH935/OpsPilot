"""The investigation replayed on what the CI cluster's real systems answered (step 9.3).

deploy/k3s/investigation-check.sh sent one alert to the agent on the CI cluster, after the load test and the pod kills,
and saved what its tool servers were answered (artifact `investigation-recorded`, here in
data/investigation-recorded/: one .jsonl per server, the alert, and the incident the agent produced). This test runs
the same alert through the same graph, with the five servers in-process answering from those files: no cluster, no
network. It must reach the incident CI reached: the same root candidates, blast radius and evidence. A question the
agent didn't ask in CI fails ("not recorded"), and so does a recorded answer it no longer asks for."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graph import build_graph, current, serializer
from app.investigation import Context
from app.state import Alert, IncidentState
from app.tools import McpTools
from mcp_servers import github, jaeger, kubernetes, loki, prometheus
from mcp_servers.common import Replay

DATA = Path(__file__).parent / "data" / "investigation-recorded"
MODULES: dict[str, ModuleType] = {
    "prometheus": prometheus,
    "loki": loki,
    "jaeger": jaeger,
    "kubernetes": kubernetes,
    "github": github,
}


# 9.7 (ADR 0028) asks other questions (logs and traces in two windows, 20 traces): this recording, made before, can't
# answer them. This PR's k8s run records new ones, which replace it in the PR's second push, and these marks go.
# strict: a stale recording that passed anyway would be a test that no longer tests anything.
RECORDED_BEFORE_9_7 = pytest.mark.xfail(strict=True, reason="recorded before 9.7's questions; re-recorded in CI")


def replays() -> dict[str, Replay]:
    return {
        name: Replay.from_file(DATA / f"{name}.jsonl", getattr(module, "VOLATILE", ()))
        for name, module in MODULES.items()
    }


@pytest.fixture(scope="module")
def replayed() -> tuple[IncidentState, dict[str, Replay]]:
    alert = Alert.model_validate_json((DATA / "alert.json").read_text(encoding="utf-8"))
    http = replays()
    servers = {}
    for name, module in MODULES.items():
        recorded_at = datetime.fromisoformat(http[name].exchanges[0].at)  # the server's "now" as it was in CI
        servers[name] = module.build(http[name], clock=lambda at=recorded_at: at)
    graph = build_graph(InMemorySaver(serde=serializer()))
    incident_id = alert.payload.incident_id
    with McpTools(servers) as tools:
        config = {"configurable": {"thread_id": incident_id}}
        graph.invoke({"incident_id": incident_id, "alerts": [alert]}, config, context=Context(tools=tools))
    return current(graph, incident_id), http


def recorded() -> dict[str, Any]:
    return json.loads((DATA / "incident.json").read_text(encoding="utf-8"))


@RECORDED_BEFORE_9_7
def test_the_same_alert_reaches_the_same_incident(replayed: tuple[IncidentState, dict[str, Replay]]) -> None:
    state, _ = replayed
    ci = recorded()
    assert state.root_candidates == ci["root_candidates"] == ["order-service"]
    assert state.blast_radius == ci["blast_radius"]
    assert state.investigated == ci["investigated"]

    # CI saves the incident from GET /api/incidents/{id}, which leaves the tools' raw answers out since 12.2b: then
    # the summaries (made from those answers), ids and queries are compared, and the answers come from the same files
    detailed = all("detail" in e for e in ci["evidence"])

    def pieces(evidence: list[dict[str, Any]]) -> set[tuple[str, str, str, str, str]]:
        answer = (lambda e: e["detail"]) if detailed else (lambda e: "")
        return {(e["source"], e["query"], e["summary"], e["data_ref"], answer(e)) for e in evidence}

    assert pieces([e.model_dump(mode="json") for e in state.evidence]) == pieces(ci["evidence"])
    assert not [e.query for e in state.evidence if e.summary.startswith("no answer")]


@RECORDED_BEFORE_9_7
def test_every_recorded_answer_was_asked_for(replayed: tuple[IncidentState, dict[str, Replay]]) -> None:
    _, http = replayed
    assert {name: [e.path for e in replay.unused()] for name, replay in http.items()} == dict.fromkeys(MODULES, [])


def test_the_recording_keeps_no_credential_and_no_address() -> None:
    from test_mcp_recorded import GIT_PERSON, _email_fields

    from mcp_servers.common import REDACTED_EMAIL

    for name, replay in replays().items():
        for exchange in replay.exchanges:
            for marker in ("Bearer ", "ghp_", "github_pat_", "ghs_", "eyJhbGci"):
                assert marker not in exchange.text, f"{name} {exchange.path}: {marker}"
            try:
                body = json.loads(exchange.text)
            except json.JSONDecodeError:
                continue
            assert all(value == REDACTED_EMAIL for value in _email_fields(body)), f"{name} {exchange.path}"
            people = GIT_PERSON.findall(json.dumps(body).replace("\\n", "\n"))
            assert all(address == REDACTED_EMAIL for address in people), f"{name} {exchange.path}"
