"""Whole investigations replayed from cassettes (step 9.5, ADR 0024 decision 6): what the real systems answered
(<server>.jsonl, mcp_servers.common.Recorder) and what the model answered (gemini.jsonl, app.llm.LlmRecorder), with
the alert and the incident CI ended with. The five servers run in-process on the recorded answers, the model is a
ReplayModel: no cluster, no network, no quota. A question CI didn't ask fails ("not recorded", with the difference),
and so does a recorded answer nobody asks for.

- data/cassettes/<name>/: recorded by the k8s workflow (investigation-check.sh, artifact investigation-recorded), each
  with its source.json (run, commit, time). Replayed, each must reach the incident CI reached.
- The round trip below records a scripted model on 9.3's recorded tool answers and replays it: the mechanism itself,
  with a probe, on real data."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from test_investigation_recorded import MODULES
from test_mcp_recorded import GIT_PERSON, _email_fields
from test_reasoning import Scripted, hypothesis, review

from app.graph import build_graph, current, run_alert, serializer
from app.llm import Guarded, LlmRecorder, MemoryLedger, Model, ReplayModel
from app.memory import IncidentHit, Memory, RunbookHit, chunks_of, runbook_evidence
from app.state import Alert, IncidentState
from app.tools import McpTools
from mcp_servers.common import REDACTED_EMAIL, Exchange, Replay

DATA = Path(__file__).parent / "data"
CASSETTES = sorted(p for p in (DATA / "cassettes").glob("*") if p.is_dir()) if (DATA / "cassettes").is_dir() else []


RUNBOOKS = Path(__file__).parents[2] / "docs" / "runbooks"  # what the agent's image copies to RUNBOOKS_DIR


class RecordedMemory(Memory):
    """What CI's memory found (11.2), read back from the incident CI ended with: which runbook sections, at which
    distance. Finding them needs the embedding model (a 440 MB download), so it is replayed like a tool's answer; the
    evidence is still made by the real code from the real runbooks, so a runbook changed since the recording shows
    up as a difference, as a changed answer does."""

    def __init__(self, hits: list[RunbookHit]) -> None:  # no model, no store: nothing is searched
        self._hits = hits

    def runbook_sections(self, text: str, k: int = 3) -> list[RunbookHit]:
        return self._hits[:k]

    def similar_incidents(self, text: str, k: int = 3) -> list[IncidentHit]:
        return []


def recorded_memory(incident: dict[str, Any]) -> RecordedMemory | None:
    """The runbook sections in CI's evidence, in the order found; None when CI's agent recalled nothing."""
    found = [e for e in incident["evidence"] if e["source"] == "memory"]
    if not found:
        return None
    at = datetime.now(UTC)
    by_ref = {runbook_evidence(RunbookHit(c, 0.0), "", at).data_ref: c for c in chunks_of(RUNBOOKS)}
    hits = []
    for e in found:
        if e["data_ref"] not in by_ref:  # an earlier incident, or a section no runbook has any more
            raise AssertionError(f"recalled {e['data_ref']}: not a runbook section here; not replayable")
        hits.append(RunbookHit(by_ref[e["data_ref"]], float(e["query"].rsplit(" ", 1)[-1])))
    return RecordedMemory(hits)


def replay(
    folder: Path, model: Model | None, record: Path | None = None, memory: Memory | None = None
) -> tuple[IncidentState, dict[str, Replay]]:
    """The folder's alert through the real graph, the tools answering from the folder's recordings."""
    alert = Alert.model_validate_json((folder / "alert.json").read_text(encoding="utf-8"))
    http = {}
    for name, module in MODULES.items():
        file = folder / f"{name}.jsonl"
        volatile = getattr(module, "VOLATILE", ())
        http[name] = Replay.from_file(file, volatile) if file.exists() else Replay([], volatile)
    servers = {name: module.build(http[name], clock=http[name].now) for name, module in MODULES.items()}
    graph = build_graph(InMemorySaver(serde=serializer()), memory=memory)
    incident_id = alert.payload.incident_id
    llm = None
    if model is not None:
        llm = Guarded(model, MemoryLedger(), recorder=LlmRecorder(record) if record else None)
    with McpTools(servers) as tools:
        run_alert(graph, incident_id, alert, tools, llm)
    return current(graph, incident_id), http


def summary(state: IncidentState | dict[str, Any], details: bool = True) -> dict[str, Any]:
    """What must come out the same: the conclusion, the hypotheses, every piece of evidence, the steps. Without
    `details` the tools' raw answers are left out: CI's incident.json comes from GET /api/incidents/{id}, which drops
    them since 12.2b. They are still checked: they are in every prompt, and a prompt that differs is "not recorded"."""
    s = state.model_dump(mode="json") if isinstance(state, IncidentState) else state
    root = s["root_cause"]
    return {
        "status": s["status"],
        "root_cause": root and (root["root_service"], root["category"], root["confidence"], root["supporting"]),
        "hypotheses": [(h["id"], h["root_service"], h["category"], h["confidence"]) for h in s["hypotheses"]],
        "evidence": sorted(
            (e["data_ref"], e["source"], e["query"], e["summary"], e["detail"] if details else "")
            for e in s["evidence"]
        ),
        # The investigation's steps: the plan and the approval (Phase 10) come after what CI recorded in Phase 9
        "steps": [e["step"] for e in s["timeline"] if e["step"] not in ("plan", "human_approval")],
        "tokens": s["token_usage"],
        "probes": s["probes"],
    }


# ── The mechanism, on 9.3's recorded tool answers ────────────────────────────────────────────────────────────────────
def unsure_then_probed() -> Scripted:
    return Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "transient", 0.6, "k8s, now")]},
        lambda r: {"reviews": [review(r, "h1", "unsure", 0.6, "k8s, now", check="the events of the last hour")]},
        {"name": "kubernetes__get_events", "args": {"minutes": 60}},  # the same request, a new query: new evidence
        lambda r: {"reviews": [review(r, "h1", "supported", 0.8, "probe 1")]},
    )


def test_a_recorded_investigation_replays_to_the_same_incident(tmp_path: Path) -> None:
    folder = DATA / "investigation-recorded"
    cassette = tmp_path / "gemini.jsonl"
    recorded, _ = replay(folder, unsure_then_probed(), record=cassette)
    model = ReplayModel.from_file(cassette)
    replayed, http = replay(folder, model)

    assert recorded.status == "diagnosed" and recorded.probes == 1  # the path this test means to cover
    assert [line["purpose"] for line in model.lines] == ["hypotheses", "verify", "probe", "verify"]
    assert any(e.summary.startswith("probe 1:") and e.source == "k8s" for e in recorded.evidence)
    assert summary(replayed) == summary(recorded)
    assert model.unused() == []
    assert "k8s, now (after the alert):" in model.lines[0]["prompt"]  # no clock reading: the same prompt each run


def test_a_changed_prompt_is_not_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = DATA / "investigation-recorded"
    cassette = tmp_path / "gemini.jsonl"
    replay(folder, unsure_then_probed(), record=cassette)
    import app.reasoning

    monkeypatch.setattr(app.reasoning, "CONFIDENT", 0.71)  # shown nowhere in a prompt: still replays
    replay(folder, ReplayModel.from_file(cassette))
    monkeypatch.setattr(app.reasoning, "SYSTEM", app.reasoning.SYSTEM + "\n- A new rule.")
    from app.llm import NotRecorded

    with pytest.raises(NotRecorded, match="hypotheses question 1 .*the prompt is the same, so the system instruction"):
        replay(folder, ReplayModel.from_file(cassette))


# ── The cassettes CI recorded ────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("folder", CASSETTES, ids=[p.name for p in CASSETTES])
def test_a_cassette_replays_to_the_incident_ci_reached(folder: Path) -> None:
    ci = json.loads((folder / "incident.json").read_text(encoding="utf-8"))
    model = ReplayModel.from_file(folder / "gemini.jsonl")
    state, http = replay(folder, model, memory=recorded_memory(ci))

    details = all("detail" in e for e in ci["evidence"])  # recorded before 12.2b: with the raw answers
    assert summary(state, details) == summary(ci, details)
    assert model.unused() == []
    assert {name: [e.path for e in r.unused()] for name, r in http.items()} == dict.fromkeys(MODULES, [])


# Addresses the prompts may show: none of a person's. The tools give the model GitHub logins, never addresses; only
# GitHub's and Anthropic's public no-reply addresses (in commit messages) and the recorder's placeholder may appear
ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PUBLIC = ("@users.noreply.github.com", "noreply@github.com", "noreply@anthropic.com", REDACTED_EMAIL)


@pytest.mark.parametrize("folder", CASSETTES, ids=[p.name for p in CASSETTES])
def test_a_cassette_keeps_no_credential_and_no_address(folder: Path) -> None:
    for file in folder.glob("*.jsonl"):
        text = file.read_text(encoding="utf-8")
        for marker in ("Bearer ", "ghp_", "github_pat_", "ghs_", "eyJhbGci", "AIza", "sk-lf-", "pk-lf-"):
            assert marker not in text, f"{file.name}: {marker}"
        for line in text.splitlines():
            row = json.loads(line)
            if file.name == "gemini.jsonl":  # the model's questions and answers
                shown = ADDRESS.findall(row["prompt"] + json.dumps(row["answer"]))
                assert all(address.endswith(PUBLIC) for address in shown), f"{file.name}: {shown}"
                continue
            exchange = Exchange.model_validate(row)  # the tools' answers: the rules of the committed recordings
            try:
                body = json.loads(exchange.text)
            except json.JSONDecodeError:
                continue
            assert all(value == REDACTED_EMAIL for value in _email_fields(body)), f"{file.name} {exchange.path}"
            people = GIT_PERSON.findall(json.dumps(body).replace("\\n", "\n"))
            assert all(address == REDACTED_EMAIL for address in people), f"{file.name} {exchange.path}"
