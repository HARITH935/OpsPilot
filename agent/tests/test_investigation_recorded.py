"""The investigation without the model, replayed on what the CI cluster's real systems answered (steps 9.3, 9.7).

deploy/k3s/investigation-check.sh sends one alert to the agent on the CI cluster, after the load test and the pod
kills, and saves what its tool servers were answered, with the alert and the incident the agent produced (artifact
`investigation-recorded`). Since 9.5 that happens with the model on, and the recording is a cassette
(data/cassettes/pod-kills-healed/). This test runs its alert through the same graph *without* a model, the path the
agent takes with the LLM switched off, the five servers in-process answering from the files: no cluster, no network.
The fixed queries must gather exactly the evidence CI gathered; then the tool calls the model chose in CI (its probes,
from gemini.jsonl) are made by hand, and every recorded answer must have been asked for. A question the agent didn't
ask in CI fails ("not recorded").

9.3's recording, made before there was a model (data/investigation-recorded/), stays for test_cassettes.py's round
trips and the dashboard's recorded health; 9.7's questions (two windows, ADR 0028) are not in it."""

from __future__ import annotations

import json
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

DATA = Path(__file__).parent / "data"
RECORDED = DATA / "cassettes" / "pod-kills-healed"  # recorded with the model on, replayed here without it
BEFORE_THE_MODEL = DATA / "investigation-recorded"  # 9.3's: test_cassettes.py's round trips, the dashboard's health
MODULES: dict[str, ModuleType] = {
    "prometheus": prometheus,
    "loki": loki,
    "jaeger": jaeger,
    "kubernetes": kubernetes,
    "github": github,
}


# 9.7 (ADR 0028) asks other questions (logs and traces in two windows, 20 traces): the cassette, recorded before, can't
# answer them. This PR's k8s run records a new one (with the recorder fixed: test_mcp_common's stamp test), which
# replaces it in a later push, and these marks go. strict: a stale recording that passed anyway would test nothing.
RECORDED_BEFORE_9_7 = pytest.mark.xfail(strict=True, reason="recorded before 9.7's questions; re-recorded in CI")


def replays(folder: Path) -> dict[str, Replay]:
    return {
        name: Replay.from_file(folder / f"{name}.jsonl", getattr(module, "VOLATILE", ()))
        for name, module in MODULES.items()
    }


def probes(folder: Path) -> list[tuple[str, str, dict[str, Any]]]:
    """The tool calls the model chose in CI, in order: each probe's answer in gemini.jsonl."""
    calls = []
    for line in (folder / "gemini.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["purpose"] == "probe" and isinstance(row["answer"], dict):
            server, _, tool = str(row["answer"].get("name", "")).partition("__")
            args = row["answer"].get("args")
            calls.append((server, tool, args if isinstance(args, dict) else {}))
    return calls


@pytest.fixture(scope="module")
def replayed() -> tuple[IncidentState, dict[str, Replay]]:
    alert = Alert.model_validate_json((RECORDED / "alert.json").read_text(encoding="utf-8"))
    http = replays(RECORDED)
    # each server's clock: when CI made its next request (Replay.now), so a printed window is the one CI printed
    servers = {name: module.build(http[name], clock=http[name].now) for name, module in MODULES.items()}
    graph = build_graph(InMemorySaver(serde=serializer()))
    incident_id = alert.payload.incident_id
    with McpTools(servers) as tools:
        config = {"configurable": {"thread_id": incident_id}}
        graph.invoke({"incident_id": incident_id, "alerts": [alert]}, config, context=Context(tools=tools))
        for server, tool, args in probes(RECORDED):  # after the gather, as in CI
            tools.call(server, tool, args)
    return current(graph, incident_id), http


def recorded() -> dict[str, Any]:
    return json.loads((RECORDED / "incident.json").read_text(encoding="utf-8"))


@RECORDED_BEFORE_9_7
def test_without_the_model_the_same_alert_gathers_the_same_evidence(
    replayed: tuple[IncidentState, dict[str, Replay]],
) -> None:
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

    gathered = [e for e in ci["evidence"] if not e["summary"].startswith("probe ")]  # the probes were the model's
    assert pieces([e.model_dump(mode="json") for e in state.evidence]) == pieces(gathered)
    assert not [e.query for e in state.evidence if e.summary.startswith("no answer")]


@RECORDED_BEFORE_9_7
def test_every_recorded_answer_was_asked_for(replayed: tuple[IncidentState, dict[str, Replay]]) -> None:
    _, http = replayed
    assert {name: [e.path for e in replay.unused()] for name, replay in http.items()} == dict.fromkeys(MODULES, [])


def test_the_recording_before_the_model_keeps_no_credential_and_no_address() -> None:
    from test_mcp_recorded import GIT_PERSON, _email_fields

    from mcp_servers.common import REDACTED_EMAIL

    for name, replay in replays(BEFORE_THE_MODEL).items():  # the cassettes: test_cassettes.py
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
