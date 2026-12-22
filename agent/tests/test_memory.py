"""The agent's memory (app/memory.py, app/embedding.py; step 11.1, ADR 0034) without a model and without a database:
the fake embedder, what is remembered and when, the runbooks cut and indexed, the graph's `store_memory` step.
The same rules on a real Postgres are in test_memory_postgres.py; the real model's in the last test (slow)."""

from __future__ import annotations

import math
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import make_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_investigation import FakeTools
from test_reasoning import CRASHES, PROBE, ROLLOUT, Scripted, hypothesis, review

from app.embedding import DIMENSIONS, MODEL, REVISION, BgeEmbedder, FakeEmbedder, embedder_from_env
from app.graph import build_graph, config, current, resume_approval, run_alert, serializer
from app.investigation import Context
from app.llm import Guarded, MemoryLedger
from app.memory import (
    LocalVectors,
    Memory,
    chunks_of,
    item_of,
    memory_from_env,
    outcome_of,
    query_of,
    symptoms_of,
)
from app.reasoning import MEMORY_NOTE, _grounded
from app.state import Hypothesis, IncidentState, RemediationPlan

RUNBOOKS = Path(__file__).parents[2] / "docs" / "runbooks"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


# ── The fake embedder ───────────────────────────────────────────────────────────────────────────────────────────────
def test_the_fake_gives_768_numbers_of_length_one_and_the_same_text_the_same_numbers() -> None:
    a, b = FakeEmbedder().embed(["the pod restarts again and again", "the pod restarts again and again"])
    assert len(a) == DIMENSIONS and a == b
    assert math.isclose(math.sqrt(dot(a, a)), 1.0)


def test_the_fake_puts_shared_words_closer() -> None:
    crash, loop, other = FakeEmbedder().embed(
        ["pod crash loop after release", "crash loop pod restarts", "kafka consumer lag grows"]
    )
    assert dot(crash, loop) > dot(crash, other)


def test_no_model_folder_means_no_embedder() -> None:
    assert embedder_from_env({}) is None
    assert isinstance(embedder_from_env({"EMBEDDING_MODEL_DIR": "/nowhere"}), BgeEmbedder)  # lazy: nothing is read yet


# ── What is remembered ──────────────────────────────────────────────────────────────────────────────────────────────
def claim(
    statement: str = "a bad release", service: str = "order-service", category: str = "faulty_release"
) -> Hypothesis:
    return Hypothesis(
        id="h1",
        statement=statement,
        root_service=service,
        category=category,
        confidence=0.9,
        supporting=["metrics:1"],
        contradicting=[],
    )


def plan(action: str = "ROLLBACK_DEPLOYMENT", target: str = "order-service") -> RemediationPlan:
    return RemediationPlan(action=action, target=target, params={}, risk="medium", rationale="why")  # type: ignore[arg-type]


def incident(**fields: Any) -> IncidentState:
    base: dict[str, Any] = {
        "incident_id": "inc-1",
        "alerts": [make_alert("e1", "order-service", ("error_rate", "restarts", "cpu_cores", "heap"))],
        "root_cause": claim(),
        "plan": plan(),
    }
    return IncidentState(**{**base, **fields})


@pytest.mark.parametrize(
    ("fields", "outcome"),
    [
        ({"plan": plan("NO_ACTION", "order-service")}, "no_action"),
        ({"approval": "rejected"}, "rejected"),
        ({"approval": "approved", "executed_at": NOW, "recovered": True}, "recovered"),
        ({"approval": "approved", "executed_at": NOW, "recovered": False}, "not_recovered"),
        ({"approval": "pending"}, None),  # still waiting for an admin: nothing to remember yet
        ({"approval": "approved"}, None),  # approved, not carried out yet
        ({"approval": "approved", "executed_at": NOW}, None),  # carried out, the recovery check has not answered
        ({"approval": "approved", "recovered": False}, None),  # the executor refused: nothing was tried, nothing learnt
        # a fix pull request (10.4): its outcome is a human's merge, which the agent never sees
        ({"plan": plan("CODE_FIX_PR"), "approval": "approved", "executed_at": NOW, "recovered": False}, None),
        ({"plan": plan("CODE_FIX_PR"), "approval": "rejected"}, "rejected"),
        ({"plan": None}, None),  # escalated: no plan
        ({"root_cause": None}, None),  # no diagnosis
    ],
)
def test_only_an_incident_with_an_outcome_is_remembered(fields: dict[str, Any], outcome: str | None) -> None:
    state = incident(**fields)
    assert (outcome_of(state) if state.plan else None) == outcome
    item = item_of(state, NOW)
    assert (item.outcome if item else None) == outcome


def test_the_remembered_text_says_what_alarmed_what_was_concluded_and_how_it_ended() -> None:
    item = item_of(incident(approval="approved", executed_at=NOW, recovered=True), NOW)
    assert item is not None
    assert item.summary == (
        "order-service alarmed on error_rate, restarts, cpu_cores. Root cause: a bad release (order-service, "
        "faulty_release). Action: ROLLBACK_DEPLOYMENT order-service; outcome: recovered."
    )
    assert (item.service, item.category, item.remediation) == (
        "order-service",
        "faulty_release",
        "ROLLBACK_DEPLOYMENT order-service",
    )


def test_symptoms_gather_every_service_that_alarmed_once() -> None:
    alerts = [
        make_alert("e1", "order-service", ("restarts", "cpu_cores")),
        make_alert("e2", "order-service", ("restarts", "heap")),
        make_alert("e3", "api-gateway", ("breakers_open",)),
    ]
    assert symptoms_of(alerts) == (
        "order-service alarmed on restarts, cpu_cores, heap; api-gateway alarmed on breakers_open"
    )


# ── Searching ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_nearest_incident_is_the_one_about_the_same_trouble() -> None:
    memory = Memory(FakeEmbedder(), LocalVectors())
    done = {"approval": "approved", "executed_at": NOW, "recovered": True}
    memory.remember(incident(incident_id="a", **done), NOW)
    memory.remember(
        incident(
            incident_id="b",
            alerts=[make_alert("e9", "inventory-service", ("consumer_lag",))],
            root_cause=claim("a slow consumer", "inventory-service", "slow_consumer"),
            plan=plan("SCALE_DEPLOYMENT", "inventory-service"),
            **done,
        ),
        NOW,
    )
    hits = memory.similar_incidents("inventory-service alarmed on consumer_lag", k=2)
    assert [h.item.incident_id for h in hits] == ["b", "a"]
    assert hits[0].distance < hits[1].distance


def test_the_same_incident_remembered_twice_is_one_row() -> None:
    memory = Memory(FakeEmbedder(), LocalVectors())
    memory.remember(incident(approval="rejected"), NOW)
    memory.remember(incident(approval="approved", executed_at=NOW, recovered=True), NOW)
    hits = memory.similar_incidents("order-service", k=5)
    assert [(h.item.incident_id, h.item.outcome) for h in hits] == [("inc-1", "recovered")]  # the later outcome


# ── The runbooks ────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.skipif(not RUNBOOKS.is_dir(), reason="the runbooks are not beside the agent")
def test_the_twelve_runbooks_are_cut_at_their_headings() -> None:
    chunks = chunks_of(RUNBOOKS)
    assert sorted({c.runbook for c in chunks}) == [f"C{n:02d}" for n in range(1, 13)]  # not the README
    first = next(c for c in chunks if c.runbook == "C01" and c.section == "Confirm it")
    assert first.body.startswith(
        "C01 · A service crash-loops after a release (config error)\n## Confirm it\n"
    )  # says which failure
    assert "kubectl rollout history" in first.body
    assert len({(c.runbook, c.section) for c in chunks}) == len(chunks)  # a key each: the table's primary key


def test_a_runbook_is_embedded_again_only_when_it_changed(tmp_path: Path) -> None:
    (tmp_path / "C01.md").write_text("# C01 · Crash loop\n\n## What you see\nrestarts\n\n## Fix\nroll back\n")
    (tmp_path / "README.md").write_text("# Runbooks\n\n## Index\nnot a runbook\n")
    memory = Memory(FakeEmbedder(), LocalVectors())
    assert memory.index_runbooks(chunks_of(tmp_path)) == 2
    assert memory.index_runbooks(chunks_of(tmp_path)) == 0  # nothing changed: the model is not asked
    (tmp_path / "C01.md").write_text("# C01 · Crash loop\n\n## What you see\nrestarts\n\n## Fix\nroll back now\n")
    assert memory.index_runbooks(chunks_of(tmp_path)) == 1  # only the section that changed
    (tmp_path / "C01.md").write_text("# C01 · Crash loop\n\n## Fix\nroll back now\n")
    assert memory.index_runbooks(chunks_of(tmp_path)) == 0
    hits = memory.runbook_sections("restarts", k=5)
    assert [(h.chunk.runbook, h.chunk.section) for h in hits] == [("C01", "Fix")]  # the removed section is gone


@pytest.mark.skipif(not RUNBOOKS.is_dir(), reason="the runbooks are not beside the agent")
def test_a_question_finds_its_runbook_section() -> None:
    memory = Memory(FakeEmbedder(), LocalVectors())
    memory.index_runbooks(chunks_of(RUNBOOKS))
    top = memory.runbook_sections("pod in CrashLoopBackOff, rollout does not finish", k=3)
    assert "C01" in [h.chunk.runbook for h in top]


# ── The graph's step ────────────────────────────────────────────────────────────────────────────────────────────────
def graph_with(memory: Memory | None) -> Any:
    return build_graph(InMemorySaver(serde=serializer()), memory=memory)


def conclude(graph: Any, root: Hypothesis) -> IncidentState:
    values: dict[str, Any] = {
        "incident_id": "inc-1",
        "alerts": [make_alert("e1", root.root_service)],
        "status": "diagnosed",
        "root_cause": root,
        "affected_services": [root.root_service],
    }
    graph.update_state(config("inc-1"), values, as_node="conclude")
    graph.invoke(None, config("inc-1"), context=Context(clock=lambda: NOW))
    return current(graph, "inc-1")


def test_a_diagnosis_with_nothing_to_change_is_remembered_at_the_end_of_the_run() -> None:
    memory = Memory(FakeEmbedder(), LocalVectors())
    state = conclude(graph_with(memory), claim("a pod was killed", "payment-service", "transient"))
    assert state.timeline[-1].step == "store_memory" and state.timeline[-1].summary == "remembered: no_action"
    assert [h.item.outcome for h in memory.similar_incidents("payment-service", k=3)] == ["no_action"]


def test_a_plan_waiting_for_an_admin_is_not_remembered_until_answered() -> None:
    memory = Memory(FakeEmbedder(), LocalVectors())
    graph = graph_with(memory)
    state = conclude(graph, claim())
    assert state.approval == "pending" and memory.similar_incidents("order-service") == []
    state = resume_approval(graph, "inc-1", "rejected", "github:alice")
    assert state.timeline[-1].summary == "remembered: rejected"
    assert [h.item.outcome for h in memory.similar_incidents("order-service")] == ["rejected"]


def test_without_a_memory_the_graph_runs_as_before() -> None:
    state = conclude(graph_with(None), claim("a pod was killed", "payment-service", "transient"))
    assert [e.step for e in state.timeline] == ["plan"]  # no store_memory line


def test_a_memory_that_fails_never_fails_the_incident() -> None:
    class Broken:
        def embed(self, texts: Any, *, query: bool = False) -> list[list[float]]:
            raise RuntimeError("model files missing")

    state = conclude(
        graph_with(Memory(Broken(), LocalVectors())), claim("a pod was killed", "payment-service", "transient")
    )
    assert state.timeline[-1].summary == "not stored: RuntimeError"
    assert state.plan is not None and state.plan.action == "NO_ACTION"  # the diagnosis stands


def test_a_pod_without_the_model_or_with_memory_switched_off_has_no_memory() -> None:
    assert memory_from_env({}, object()) is None
    assert memory_from_env({"EMBEDDING_MODEL_DIR": "/opt/model", "MEMORY_ENABLED": "false"}, object()) is None


def test_the_image_downloads_the_model_revision_the_code_names() -> None:
    """Two places name the model's files (the Dockerfile fetches them, app/embedding.py documents them): one pin."""
    dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text(encoding="utf-8")
    assert f"ARG MODEL={MODEL}\n" in dockerfile and f"ARG REVISION={REVISION}\n" in dockerfile


# ── Recalling inside a look (11.2) ──────────────────────────────────────────────────────────────────────────────────
def investigate(memory: Memory | None) -> tuple[IncidentState, Scripted]:
    """The real graph, scripted model, fake tools: api-gateway alarms, order-service's rollout is the cause."""
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.8, ROLLOUT, CRASHES)]},
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT, CRASHES)]},
        PROBE,
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT, CRASHES)]},
    )
    graph = build_graph(InMemorySaver(serde=serializer()), memory=memory)
    alert = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    return run_alert(graph, "inc-1", alert, FakeTools(), Guarded(model, MemoryLedger())), model


def test_the_query_is_what_alarmed_then_each_evidence_line_cut_short_and_never_memory_itself() -> None:
    state = incident(evidence=[])
    assert query_of(state).startswith("order-service alarmed on error_rate, restarts, cpu_cores. ")
    loud = {"summary": "word " * 100, "query": "q", "timestamp": NOW, "detail": ""}
    from app.state import Evidence

    state = state.model_copy(
        update={
            "evidence": [
                Evidence(source="logs", data_ref="logs:1", **loud),
                Evidence(source="memory", data_ref="memory:C01:fix", **{**loud, "summary": "from a runbook"}),
            ]
        }
    )
    text = query_of(state)
    assert "from a runbook" not in text and len(text) < 1500 and "word word" in text


def test_recalled_runbooks_and_earlier_incidents_reach_the_model_as_cited_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.memory.RUNBOOK_MAX_DISTANCE", 2.0)  # the fake's words overlap little: show what it finds
    monkeypatch.setattr("app.memory.INCIDENT_MAX_DISTANCE", 2.0)
    memory = Memory(FakeEmbedder(), LocalVectors())
    memory.index_runbooks(chunks_of(RUNBOOKS))
    earlier = incident(
        incident_id="earlier-incident",
        alerts=[make_alert("e0", "api-gateway", ("error_share_5xx",))],
        approval="approved",
        executed_at=NOW,
        recovered=True,
    )
    memory.remember(earlier, NOW)
    state, model = investigate(memory)
    steps = [e.step for e in state.timeline]
    assert steps[steps.index("gather") + 1] == "recall_memory"
    found = [e for e in state.evidence if e.source == "memory"]
    runbooks = [e for e in found if e.data_ref.startswith("memory:C")]
    assert len(runbooks) == 3 and any(e.data_ref == "memory:earlier-" for e in found)
    assert all(e.query and e.detail for e in runbooks)  # the query used, and the section's text to read
    assert state.similar_incidents[0]["incident_id"] == "earlier-incident"
    first = model.asked[0].prompt
    assert MEMORY_NOTE in first and all(f"[{e.data_ref}]" in first for e in found)  # read, and citable
    assert "recalled 3 runbook sections" in next(e.summary for e in state.timeline if e.step == "recall_memory")


def test_a_runbook_nothing_like_the_trouble_is_not_shown_and_the_prompt_stays_as_without_memory(
    tmp_path: Path,
) -> None:
    (tmp_path / "C99.md").write_text("# C99 · Tea\n\n## Brewing\nboil water, steep leaves three minutes, add milk\n")
    memory = Memory(FakeEmbedder(), LocalVectors())
    memory.index_runbooks(chunks_of(tmp_path))
    state, model = investigate(memory)
    assert next(e.summary for e in state.timeline if e.step == "recall_memory") == "recalled nothing close"
    assert not [e for e in state.evidence if e.source == "memory"] and MEMORY_NOTE not in model.asked[0].prompt


def test_a_broken_memory_costs_the_look_nothing_but_a_timeline_line() -> None:
    class Broken:
        def embed(self, texts: Any, *, query: bool = False) -> list[list[float]]:
            raise RuntimeError("model files missing")

    state, _ = investigate(Memory(Broken(), LocalVectors()))
    assert next(e.summary for e in state.timeline if e.step == "recall_memory") == "memory unavailable: RuntimeError"
    assert state.status == "diagnosed" and state.root_cause is not None  # the diagnosis stands


def test_without_a_memory_there_is_no_recall_step() -> None:
    state, _ = investigate(None)
    assert "recall_memory" not in [e.step for e in state.timeline]


def test_a_hypothesis_resting_on_memory_alone_is_rejected() -> None:
    base = {"root_service": "order-service", "category": "faulty_release", "statement": "s"}
    ids = {"memory:C05:fix", "metrics:1"}
    alone = {"supporting": ["memory:C05:fix"], "confidence": 0.9}
    assert _grounded("h1", base, alone, ["order-service"], ids)[0] is None
    assert "memory alone" in _grounded("h1", base, alone, ["order-service"], ids)[1]
    next_to_evidence = {"supporting": ["memory:C05:fix", "metrics:1"], "confidence": 0.9}
    assert _grounded("h1", base, next_to_evidence, ["order-service"], ids)[0] is not None


# ── The real model ──────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.slow
@pytest.mark.skipif(not os.environ.get("EMBEDDING_MODEL_DIR"), reason="no model folder (the image check sets it)")
def test_the_real_model_puts_a_failing_release_next_to_its_runbook_not_next_to_an_unrelated_one() -> None:
    embedder = embedder_from_env(os.environ)
    assert embedder is not None
    [question] = embedder.embed(["a new pod keeps restarting after the release and never gets ready"], query=True)
    close, far = embedder.embed(
        [
            "A Deployment's new pod restarts again and again: CrashLoopBackOff. The rollout does not finish.",
            "A Kafka consumer falls behind: the lag of its group grows while messages pile up.",
        ]
    )
    assert len(question) == DIMENSIONS and math.isclose(dot(question, question), 1.0, rel_tol=1e-3)
    assert dot(question, close) > dot(question, far)
