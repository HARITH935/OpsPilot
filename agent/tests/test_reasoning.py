"""The LLM's half of the investigation (app/reasoning.py, step 9.4) through the real graph: hand-made tool answers in
C05's shape (test_investigation.FakeTools) and a scripted model that answers what each test says, in the shape the
request's schema demands. What is checked is what code does with the answers: grounding, the verifier's verdicts,
the probe loop, the limits, escalation."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_consumer import SETTLE, FakePublisher, message
from test_investigation import AT, HEALED, FakeTools

from app.comparison import MEASURES
from app.consumer import Handler
from app.graph import build_graph, config, current, run_alert, serializer
from app.investigation import Context
from app.llm import Guarded, LlmRequest, LlmUnavailable, MemoryLedger
from app.reasoning import (
    MAX_LISTED_IDS,
    MAX_STEPS,
    _grounded,
    _hypotheses_schema,
    _reviews_schema,
    after_gather,
    after_verifier,
    known_services,
    look_steps,
)
from app.state import Evidence, Hypothesis, IncidentState
from app.store import MemoryStore

Step = dict[str, Any] | Callable[[LlmRequest], dict[str, Any]] | LlmUnavailable


class Scripted:
    """A model that answers from a script, one entry per question; records every question."""

    name = "scripted"

    def __init__(self, *script: Step) -> None:
        self.script = list(script)
        self.asked: list[LlmRequest] = []

    def generate(self, request: LlmRequest) -> tuple[dict[str, Any], int]:
        self.asked.append(request)
        step = self.script.pop(0)
        if isinstance(step, LlmUnavailable):
            raise step
        return (step(request) if callable(step) else step), 1_000


def ref(request: LlmRequest, text: str) -> str:
    """The id of the first piece of evidence whose line in the prompt contains `text`."""
    line = next(line for line in request.prompt.splitlines() if line.startswith("[") and text in line)
    return line[1 : line.index("]")]


def hypothesis(
    r: LlmRequest, service: str, category: str, confidence: float, *cite: str, ids: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "statement": f"{service}: {category}",
        "root_service": service,
        "category": category,
        "confidence": confidence,
        "supporting": [ref(r, text) for text in cite] + list(ids),
        "contradicting": [],
    }


def review(
    r: LlmRequest,
    hid: str,
    verdict: str,
    confidence: float,
    *cite: str,
    check: str = "",
    ids: tuple[str, ...] = (),
    alternative: str = "",
) -> dict[str, Any]:
    return {
        "id": hid,
        "verdict": verdict,
        "confidence": confidence,
        "supporting": [ref(r, text) for text in cite] + list(ids),
        "contradicting": [],
        "reason": f"{verdict} by the evidence",
        "alternative": alternative,
        "next_check": check,
    }


def diagnose(model: Scripted, tools: FakeTools | None = None, **guard: Any) -> IncidentState:
    graph = build_graph(InMemorySaver(serde=serializer()))
    llm = Guarded(model, MemoryLedger(), **guard)
    alert = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    return run_alert(graph, "inc-1", alert, tools or FakeTools(), llm)


ROLLOUT = "env FAULT_ERROR_RATE"  # order-service's new revision (test_investigation's C05 shape)
CRASHES = "IllegalStateException: injected 500"  # its error logs
PROBE = {"name": "prometheus__query_promql", "args": {"query": "sum by (job) (up)", "at": AT}}  # one targeted check


def test_a_supported_hypothesis_becomes_the_root_cause_with_its_citations() -> None:
    model = Scripted(
        lambda r: {
            "hypotheses": [
                hypothesis(r, "order-service", "faulty_release", 0.8, ROLLOUT, CRASHES),
                hypothesis(r, "api-gateway", "config_error", 0.2, "api-gateway.error_share_5xx"),
            ]
        },
        lambda r: {
            "reviews": [
                review(r, "h1", "supported", 0.85, ROLLOUT, CRASHES, alternative="api-gateway, config_error"),
                review(r, "h2", "refuted", 0.05, "api-gateway.error_share_5xx"),
            ]
        },
        PROBE,  # 9.7: checked once even though the reviewer agreed
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT, CRASHES, "probe 1:")]},
    )
    state = diagnose(model)

    assert state.status == "diagnosed"
    root = state.root_cause
    assert root is not None and (root.root_service, root.category, root.confidence) == (
        "order-service",
        "faulty_release",
        0.85,
    )
    by_ref = {e.data_ref: e for e in state.evidence}
    assert [by_ref[i].source for i in root.supporting] == ["changes", "logs", "metrics"]  # real evidence; the probe's
    assert [h.id for h in state.hypotheses] == ["h1"]  # h2 refuted
    assert [r.purpose for r in model.asked] == ["hypotheses", "verify", "probe", "verify"]
    assert state.token_usage == 4_000 and state.probes == 1
    steps = [e.step for e in state.timeline]
    assert steps[-6:] == ["hypotheses", "verifier", "probe", "verifier", "conclude", "plan"] and state.step_count == 14
    assert "h2 refuted" in state.timeline[-5].summary
    assert "alternative: api-gateway, config_error" in state.timeline[-5].summary
    probe = model.asked[2]  # the probe is briefed with the reviewer's alternative
    assert "strongest alternative: api-gateway, config_error" in probe.prompt
    assert "tell the leading hypothesis from the alternative" in probe.prompt
    verify = model.asked[1]
    assert "strongest alternative" in verify.prompt and "supported only if the evidence rules that" in verify.prompt
    item = verify.schema["properties"]["reviews"]["items"]  # type: ignore[index]
    assert "alternative" in item["required"] and "alternative" in item["properties"]

    first = model.asked[0]  # what the model was shown and allowed to answer
    schema = first.schema["properties"]["hypotheses"]["items"]["properties"]  # type: ignore[index]
    assert {"order-service", "redis"} <= set(schema["root_service"]["enum"])  # redis: from the pods, not Jaeger
    gathered = [e.data_ref for e in state.evidence if not e.summary.startswith("probe ")]  # the probe came later
    assert schema["supporting"]["items"]["enum"] == gathered
    # 9.9: C05's errors are still out of normal at the alarm's end, so "transient" is not among the 11 categories
    assert "faulty_release" in schema["category"]["enum"] and len(schema["category"]["enum"]) == 10
    assert "transient" not in schema["category"]["enum"] and '(Not offered: "transient".' in first.prompt
    assert '"changes": ["env FAULT_ERROR_RATE' in first.prompt  # the tools' answers, not only the summaries


def test_transient_is_not_offered_while_an_alarm_signal_is_still_out() -> None:
    """9.9 (ADR 0035): five of the third graded run's nine misses said "transient" while the fault went on. Code reads
    the alarm's signals against their normal before it; one still out of normal and not recovering takes "transient"
    off the schema, and an answer that names it anyway is dropped like an unknown category."""
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "transient", 0.9, "alarm signal")]},
    )
    state = diagnose(model)  # C05's errors: 0 % before, 12 % at the alarm's end

    assert state.ongoing == ["api-gateway.error_share_5xx"]
    asked = model.asked[0]
    enum = asked.schema["properties"]["hypotheses"]["items"]["properties"]["category"]["enum"]  # type: ignore[index]
    assert "transient" not in enum
    assert "- transient:" not in asked.prompt and "api-gateway.error_share_5xx." in asked.prompt
    assert state.hypotheses == [] and state.status == "escalated"  # the answer named it anyway: not kept
    dropped = next(e.summary for e in state.timeline if e.step == "hypotheses")
    assert "category 'transient' not offered: the trouble is still going on" in dropped


def test_transient_is_offered_once_the_alarm_signals_are_back_to_normal() -> None:
    """The same spike, over by the alarm's end (a pod killed and replaced): "transient" may well be the answer."""
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "transient", 0.8, "alarm signal")]},
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, "alarm signal")]},
        PROBE,
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, "alarm signal")]},
    )
    state = diagnose(model, FakeTools(signal=HEALED))

    assert state.ongoing == [] and "(Not offered" not in model.asked[0].prompt
    assert state.root_cause is not None and state.root_cause.category == "transient"
    signal = next(e for e in state.evidence if e.summary.startswith("alarm signal"))
    assert signal.summary.endswith("at the alarm's end 0 %: back to normal")


def test_invented_ids_unknown_services_and_categories_are_dropped() -> None:
    model = Scripted(
        lambda r: {
            "hypotheses": [
                hypothesis(r, "order-service", "faulty_release", 0.9, ids=("changes:deadbeef",)),
                hypothesis(r, "mystery-service", "faulty_release", 0.9, ROLLOUT),
                hypothesis(r, "order-service", "code_bug", 0.7, CRASHES, ids=("logs:00000000",)),
            ]
        },
        lambda r: {"reviews": [review(r, "h3", "supported", 0.9, CRASHES, ids=("traces:00000000",))]},
        PROBE,
        lambda r: {"reviews": [review(r, "h3", "supported", 0.9, CRASHES, ids=("traces:00000000",))]},
    )
    state = diagnose(model)

    made = next(e.summary for e in state.timeline if e.step == "hypotheses")
    assert "h1: cites no evidence that exists" in made and "h2: unknown service 'mystery-service'" in made
    assert state.root_cause is not None and state.root_cause.id == "h3"
    assert len(state.root_cause.supporting) == 1  # the invented ids are gone, the real one stays


def test_a_long_incidents_schema_doesnt_list_its_ids_but_invented_ones_are_still_dropped() -> None:
    """The approved run of 2026-12-25: Gemini refused a third look's schema with 160 ids ("too many states")."""

    def cites(count: int) -> list[dict[str, Any]]:
        ids = [f"metrics:{n:08x}" for n in range(count)]
        hypothesis_ = _hypotheses_schema(["order-service"], ids, ["code_bug"])["properties"]["hypotheses"]["items"]
        review_ = _reviews_schema(["h1"], ids)["properties"]["reviews"]["items"]
        return [s["properties"][k]["items"] for s in (hypothesis_, review_) for k in ("supporting", "contradicting")]

    assert all(len(c["enum"]) == MAX_LISTED_IDS for c in cites(MAX_LISTED_IDS))
    assert all(c == {"type": "string"} for c in cites(MAX_LISTED_IDS + 1))

    base = {"statement": "s", "root_service": "order-service", "category": "code_bug"}
    answer = {"confidence": 0.9, "supporting": ["metrics:real", "metrics:invented"], "contradicting": []}
    kept, _ = _grounded("h1", base, answer, ["order-service"], {"metrics:real"})
    assert kept is not None and kept.supporting == ["metrics:real"]
    nothing, why = _grounded(
        "h1", base, {**answer, "supporting": ["metrics:invented"]}, ["order-service"], {"metrics:real"}
    )
    assert nothing is None and "cites no evidence that exists" in why


def test_a_dependency_that_has_no_pod_left_can_still_be_named() -> None:
    """C09 in the sixth graded run: Redis scaled to 0, "pods wanted: redis DOWN to 0 (before 1)" in the evidence, and
    "redis" not among the services the answer could name."""
    series = [
        {"labels": {"deployment": "inventory-service", "when": "now"}, "last": 1},
        {"labels": {"statefulset": "redis", "when": "now"}, "last": 0},
        {"labels": {"statefulset": "redis", "when": "before"}, "last": 1},
    ]
    wanted = next(m for m in MEASURES if m.what == "pods wanted")
    item = Evidence(
        source="metrics",
        query=f'prometheus.query_promql({{"query": "{wanted.query}"}})',
        timestamp=T0,
        summary="pods wanted: redis DOWN to 0 (before 1)",
        detail=json.dumps({"series": series}),
        data_ref="metrics:1",
    )
    state = IncidentState(incident_id="i", alerts=[make_alert("e1", service="api-gateway")], evidence=[item])
    assert {"redis", "inventory-service"} <= set(known_services(state))


def test_unsure_is_never_confident_so_a_probe_asks_one_more_question() -> None:
    tools = FakeTools()
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.6, ROLLOUT)]},
        lambda r: {"reviews": [review(r, "h1", "unsure", 0.9, ROLLOUT, check="the 5xx share since the rollout")]},
        {"name": "prometheus__query_promql", "args": {"query": "sum by (job) (up)", "at": AT}},
        lambda r: {"reviews": [review(r, "h1", "supported", 0.8, ROLLOUT, "probe 1:")]},
    )
    state = diagnose(model, tools)

    assert [r.purpose for r in model.asked] == ["hypotheses", "verify", "probe", "verify"]
    asked = model.asked[2]
    assert [f.name for f in asked.functions] == ["prometheus__query_promql", "kubernetes__get_pods"]
    assert "the 5xx share since the rollout" in asked.prompt and "Already asked" in asked.prompt
    assert ("prometheus", "query_promql", {"query": "sum by (job) (up)", "at": AT}) in tools.calls  # run by code
    probed = next(e for e in state.evidence if e.summary.startswith("probe 1:"))
    assert probed.source == "metrics" and probed.query == (
        'prometheus.query_promql({"at": "2026-12-14T09:00:00Z", "query": "sum by (job) (up)"})'
    )
    assert state.status == "diagnosed" and state.probes == 1
    assert state.root_cause is not None and probed.data_ref in state.root_cause.supporting


def test_after_three_probes_without_certainty_a_human_decides() -> None:
    def unsure(r: LlmRequest) -> dict[str, Any]:
        return {"reviews": [review(r, "h1", "unsure", 0.5, ROLLOUT, check="something else")]}

    probes = [{"name": "prometheus__query_promql", "args": {"query": f"q{n}", "at": AT}} for n in range(3)]
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.5, ROLLOUT)]},
        unsure,
        *(step for p in probes for step in (p, unsure)),
    )
    state = diagnose(model)

    assert len(model.asked) == 8 and state.probes == 3
    assert state.status == "escalated" and state.root_cause is None
    conclusion = next(e.summary for e in state.timeline if e.step == "conclude")
    assert "after 3 probes" in conclusion and "best guess: h1 order-service" in conclusion
    assert state.timeline[-1].step == "plan" and state.plan is None and state.approval is None  # nothing to approve
    assert state.step_count == 18 <= MAX_STEPS


def test_the_kill_switch_escalates_without_asking_the_model() -> None:
    model = Scripted()
    state = diagnose(model, kill_switch=True)

    assert model.asked == [] and state.status == "escalated" and state.hypotheses == []
    assert "LLM_KILL_SWITCH" in next(e.summary for e in state.timeline if e.step == "hypotheses")


def test_a_failed_verification_is_not_trusted() -> None:
    busy = LlmUnavailable("Gemini answered 503: overloaded")
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.95, ROLLOUT)]},
        busy,  # the review
        busy,  # the probe (a second chance, 9.7)
        busy,  # the review again
    )
    state = diagnose(model)

    assert "not verified: Gemini answered 503" in next(e.summary for e in state.timeline if e.step == "verifier")
    assert [e.step for e in state.timeline][-5:] == ["verifier", "probe", "verifier", "conclude", "plan"]
    assert state.status == "escalated" and state.hypotheses[0].confidence < 0.7
    assert "best guess: h1 order-service faulty_release 0.69" in state.timeline[-2].summary  # the conclusion


def test_a_failed_review_gets_a_second_chance_through_the_probe() -> None:
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.8, ROLLOUT)]},
        LlmUnavailable("Gemini answered 503: overloaded"),
        PROBE,
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT, "probe 1:")]},
    )
    state = diagnose(model)
    assert state.status == "diagnosed" and state.probes == 1
    assert "(none given)" in model.asked[2].prompt  # the failed review left no question and no alternative


def test_the_routes_keep_within_25_steps_and_3_probes_per_look() -> None:
    llm = SimpleNamespace(context=SimpleNamespace(llm=object()))
    none = SimpleNamespace(context=SimpleNamespace(llm=None))
    assert after_gather(IncidentState(incident_id="i", step_count=22), llm) == "hypotheses"  # type: ignore[arg-type]
    assert after_gather(IncidentState(incident_id="i", step_count=23), llm) == "conclude"  # type: ignore[arg-type]
    assert after_gather(IncidentState(incident_id="i", step_count=8), none) == "end"  # type: ignore[arg-type]
    later = IncidentState(incident_id="i", step_count=45, look_step=23)  # a later look: 22 steps of its own
    assert look_steps(later) == 22 and after_gather(later, llm) == "hypotheses"  # type: ignore[arg-type]

    h = Hypothesis(
        id="h1",
        statement="s",
        root_service="a",
        category="code_bug",
        confidence=0.5,
        supporting=["x"],
        contradicting=[],
    )
    unsure = {"incident_id": "i", "hypotheses": [h], "next_check": "look", "step_count": 12, "probes": 1}
    assert after_verifier(IncidentState(**unsure)) == "probe"
    assert after_verifier(IncidentState(**{**unsure, "probes": 3})) == "conclude"
    assert after_verifier(IncidentState(**{**unsure, "next_check": ""})) == "conclude"
    assert after_verifier(IncidentState(**{**unsure, "step_count": 23})) == "conclude"
    assert after_verifier(IncidentState(**{**unsure, "step_count": 48, "look_step": 30})) == "probe"  # 18 of its own
    sure = h.model_copy(update={"confidence": 0.7})
    assert after_verifier(IncidentState(**{**unsure, "hypotheses": [sure]})) == "conclude"
    # 9.7: a look's first review is checked once, however sure, without a question, or after a failed review
    first = {**unsure, "probes": 0, "next_check": ""}
    assert after_verifier(IncidentState(**{**first, "hypotheses": [sure]})) == "probe"
    assert after_verifier(IncidentState(**{**first, "step_count": 23})) == "conclude"  # no room: conclude anyway
    assert after_verifier(IncidentState(**{**first, "hypotheses": []})) == "conclude"


def test_a_later_look_is_told_the_earlier_conclusion_and_sees_its_evidence_in_short() -> None:
    """9.7: the alarms go on 6 minutes later, so a second look; it is told what the first concluded, reads the first
    look's evidence as summaries (citable) and its own in full, and its conclusion is the incident's."""

    def look(category: str) -> list[Any]:
        return [
            lambda r: {"hypotheses": [hypothesis(r, "order-service", category, 0.8, ROLLOUT)]},
            lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT)]},
            PROBE,
            lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT)]},
        ]

    model = Scripted(*look("transient"), *look("faulty_release"))
    graph = build_graph(InMemorySaver(serde=serializer()))
    llm = Guarded(model, MemoryLedger())
    for event, minutes in (("e1", 0), ("e2", 6)):
        alert = make_alert(event, service="api-gateway", features=("error_share_5xx",), at=timedelta(minutes=minutes))
        state = run_alert(graph, "inc-1", alert, FakeTools(signal=HEALED), llm)  # healed: "transient" is offered

    assert state.looks == 2 and len(model.asked) == 8 and state.status == "diagnosed"
    assert state.root_cause is not None and state.root_cause.category == "faulty_release"  # the newest look's
    assert state.concluded[0].startswith("look 1, at 2026-12-14T09:00:00Z: root cause: order-service, transient (0.85)")
    assert state.concluded[1].startswith("look 2, at 2026-12-14T09:06:00Z: root cause: order-service, faulty_release")

    first, second = model.asked[0].prompt, model.asked[4].prompt
    assert "Earlier looks" not in first
    assert "Earlier looks at this incident" in second and "- look 1, at 2026-12-14T09:00:00Z: root cause:" in second
    older, _, newer = second.partition("\n\nEvidence:\n")
    assert older.count("\n[") == state.look_evidence and "  answer:" not in older  # earlier: one line each
    shown = 1 + newer.split("\n\nForm ")[0].count("\n[")  # its own, in full: all but its probe's (not asked yet)
    assert shown == len(state.evidence) - state.look_evidence - 1 and "\n  answer: " in newer
    assert look_steps(state) == 13  # dependency analysis … conclude, plan: the second look's own


def look(category: str, verdict: str = "supported") -> list[Step]:
    """One whole look's answers: a hypothesis, a review, the look's probe, the review after it."""
    return [
        lambda r: {"hypotheses": [hypothesis(r, "order-service", category, 0.8, ROLLOUT)]},
        lambda r: {"reviews": [review(r, "h1", verdict, 0.85, ROLLOUT)]},
        PROBE,
        lambda r: {"reviews": [review(r, "h1", verdict, 0.85, ROLLOUT)]},
    ]


def alarms(model: Scripted, *seconds: int, llm: Guarded | None = None) -> IncidentState:
    """The same service alarming at these offsets (seconds after the first alert), each alert through the graph. Its
    signal is back to normal at each alarm's end (9.9), so a scripted "transient" stands where these tests need it."""
    graph, llm = build_graph(InMemorySaver(serde=serializer())), llm or Guarded(model, MemoryLedger())
    for n, s in enumerate(seconds):
        alert = make_alert(f"e{n}", service="api-gateway", features=("error_share_5xx",), at=timedelta(seconds=s))
        state = run_alert(graph, "inc-1", alert, FakeTools(signal=HEALED), llm)
    return state


def test_an_alarm_after_a_transient_conclusion_gets_a_look_and_is_told_why() -> None:
    """9.8 (ADR 0030), C08 in the second graded run: a false alarm's look concluded "transient" (healed by itself);
    the fault's alarm from the same service 1.5 min later started no look (same service, not 5 minutes on), so
    "transient" stood. An alarm after "transient" contradicts it: a look, told why."""
    model = Scripted(*look("transient"), *look("faulty_release"))
    # 120 s: a look (the 5-minute rule alone would wait); 180 s: none, look 2 did not say "transient"
    state = alarms(model, 0, 120, 180)

    assert state.looks == 2 and state.look_cause == "after_transient" and len(model.asked) == 8
    assert state.root_cause is not None and state.root_cause.category == "faulty_release"
    why = 'This look began because the detector alarmed again after look 1 concluded "transient"'
    assert why not in model.asked[0].prompt and why in model.asked[4].prompt
    assert all(why in q.prompt for q in model.asked[4:])  # every question of the look (the probe's too)
    analyses = [e.summary for e in state.timeline if e.step == "dependency_analysis"]
    assert analyses[0].startswith("look 1, because the first alert: ")
    assert analyses[1].startswith('look 2, because an alarm after look 1 concluded "transient": ')


def test_a_look_knows_whether_the_one_before_called_it_healed() -> None:
    """ADR 0045: what the plan needs to stop believing "healed by itself". Also when the look has another cause: a new
    service's alarm comes after "transient" just as well."""
    assert alarms(Scripted(*look("transient")), 0).came_back is False
    assert alarms(Scripted(*look("transient"), *look("transient")), 0, 120).came_back is True
    other_first = Scripted(*look("faulty_release"), *look("transient"))
    assert alarms(other_first, 0, 300).came_back is False  # nothing was called healed before this look
    between = Scripted(*look("transient"), *look("faulty_release"), *look("transient"))
    assert alarms(between, 0, 120, 420).came_back is True  # another conclusion in between doesn't undo the first (C03)

    graph, model = build_graph(InMemorySaver(serde=serializer())), Scripted(*look("transient"), *look("transient"))
    llm = Guarded(model, MemoryLedger())
    for n, service in enumerate(("api-gateway", "payment-service")):
        alert = make_alert(f"e{n}", service=service, features=("error_share_5xx",), at=timedelta(seconds=120 * n))
        state = run_alert(graph, "inc-1", alert, FakeTools(signal=HEALED), llm)
    assert state.look_cause == "new_service" and state.came_back is True


def test_a_fault_after_three_false_alarms_is_looked_at() -> None:
    """C08 on 2026-12-29 (ADR 0046), with its order of events: false alarms use all three looks, each "transient"; then
    the fault alarms. It gets an incident of its own, and that one's look finds it."""
    model = Scripted(*look("transient"), *look("transient"), *look("transient"), *look("resource_saturation"))
    graph = build_graph(InMemorySaver(serde=serializer()))
    handler = Handler(
        store=MemoryStore(),
        graph=graph,
        publisher=FakePublisher(),
        tools=lambda: nullcontext(FakeTools(signal=HEALED)),
        llm=Guarded(model, MemoryLedger()),
        settle=SETTLE,
    )

    def alarm(event_id: str, seconds: int) -> str:
        return handler.handle(message(event_id, "order-service", ("error_share_5xx",), seconds))

    assert alarm("e1", 0) == "new_incident"
    assert handler.look_if_due(T0 + SETTLE) == "det-e1"  # look 1
    assert alarm("e2", 230) == "joined"  # look 2, at once: an alarm after "transient"
    assert alarm("e3", 400) == "joined"
    assert handler.look_if_due(T0 + timedelta(seconds=530)) == "det-e1"  # look 3, 5 minutes after look 2
    assert current(graph, "det-e1").looks == 3 and len(model.asked) == 12

    assert alarm("fault", 630) == "new_incident"
    assert alarm("fault2", 700) == "joined"
    assert handler.look_if_due(T0 + timedelta(seconds=630) + SETTLE) == "det-fault"
    found = current(graph, "det-fault")
    assert found.looks == 1 and found.root_cause is not None and found.root_cause.category == "resource_saturation"
    assert found.plan is not None and found.plan.action == "SCALE_DEPLOYMENT" and found.approval == "pending"
    old = current(graph, "det-e1")
    assert len(old.alerts) == 3 and old.looks == 3 and handler._due == {}  # the old one is left as it ended


def test_after_any_other_conclusion_the_same_alarm_waits_for_the_five_minutes() -> None:
    """Only "transient" claims the trouble is over: a diagnosed fault or an escalation is not contradicted by more
    alarms, so they still get the next look from 9.7's rules (a new service, or 5 minutes on)."""
    for verdict, status in (("supported", "diagnosed"), ("refuted", "escalated")):
        alone = Scripted(*look("faulty_release", verdict))
        assert alarms(alone, 0).status == status
        model = Scripted(*look("faulty_release", verdict))
        state = alarms(model, 0, 120)
        assert state.looks == 1 and len(model.asked) == len(alone.asked), verdict  # no second look, nothing asked
    model = Scripted(*look("faulty_release"), *look("faulty_release"))
    assert alarms(model, 0, 120, 300).look_cause == "alarms_went_on"  # 5 minutes on: 9.7's look
    assert "This look began because" not in model.asked[4].prompt  # told only after "transient"


def test_each_look_has_its_own_token_budget() -> None:
    """9.8 (ADR 0030): C05 and C06 had the right answer in the second graded run when the incident-wide budget
    refused their last review. The budget now counts per look, as the 25 steps do: a later look starts from 0."""
    spent: list[int] = []

    class Watched(Guarded):
        def ask(self, request: LlmRequest, spent_so_far: int) -> Any:  # type: ignore[override]
            spent.append(spent_so_far)
            return super().ask(request, spent_so_far)

    model = Scripted(*look("transient"), *look("faulty_release"))
    state = alarms(model, 0, 120, llm=Watched(model, MemoryLedger()))
    assert state.token_usage == 8_000 and state.look_tokens == 4_000  # the second look began after 4 answers
    assert spent == [0, 1_000, 2_000, 3_000, 0, 1_000, 2_000, 3_000]

    one_look = max(q.estimate() for q in model.asked) + 3_000  # the largest question on top of a look's 3 answers
    model = Scripted(*look("transient"), *look("faulty_release"))
    state = alarms(model, 0, 120, llm=Guarded(model, MemoryLedger(), look_tokens=one_look))
    assert len(model.asked) == 8 and state.status == "diagnosed"
    assert 7_000 + model.asked[7].estimate() > one_look  # counted incident-wide, its last question would be refused


def test_answers_in_odd_shapes_are_survived_not_crashed_on() -> None:
    """The schema makes these unlikely, but a crash here would stop the consumer loop, and the cached answer would
    crash it again after every restart."""
    model = Scripted(
        {"hypotheses": [None, "order-service", {"root_service": "order-service", "supporting": "changes:1"}, {}]},
    )
    state = diagnose(model)
    assert state.status == "escalated" and state.hypotheses == []

    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.5, ROLLOUT)]},
        lambda r: {"reviews": [review(r, "h1", "unsure", 0.5, ROLLOUT, check="the 5xx share")]},
        {"name": "kubernetes__get_events", "args": ["order-service"]},  # arguments as a list: the tool gets none
        {"reviews": {"h1": "supported"}},  # an object instead of a list: no review, so not confident
    )
    tools = FakeTools()
    state = diagnose(model, tools)
    assert state.status == "escalated" and state.probes == 1 and state.hypotheses[0].confidence < 0.7
    assert [a for s, t, a in tools.calls if t == "get_events"] == [{"minutes": 30}, {}]  # the specialist's, the probe's


def test_a_probe_that_brings_nothing_new_is_still_bounded() -> None:
    """A repeated query adds no evidence, so the verifier's question is the same and the cache answers it: the loop
    costs nothing more and still stops at 3 probes."""
    model = Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.5, ROLLOUT)]},
        lambda r: {"reviews": [review(r, "h1", "unsure", 0.5, ROLLOUT, check="the pods")]},
        {"name": "kubernetes__get_pods", "args": {}},  # the k8s specialist asked exactly this already
    )
    state = diagnose(model)
    assert len(model.asked) == 3 and state.probes == 3 and state.status == "escalated"


def test_the_prompt_doesnt_depend_on_when_the_investigation_runs() -> None:
    # Kubernetes and GitHub evidence carries the moment it was asked; the prompt says "now" for it, so the same
    # evidence makes the same question, and a cassette recorded in CI replays later (9.5)
    prompts = []
    for clock in (T0 + timedelta(seconds=5), T0 + timedelta(minutes=7, seconds=31)):
        model = Scripted({"hypotheses": []})
        graph = build_graph(InMemorySaver(serde=serializer()))
        context = Context(tools=FakeTools(), llm=Guarded(model, MemoryLedger()), clock=lambda at=clock: at)
        alert = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
        graph.invoke({"incident_id": "inc-1", "alerts": [alert]}, config("inc-1"), context=context)
        state = current(graph, "inc-1")
        assert {e.timestamp for e in state.evidence if e.source == "k8s"} == {clock}  # the state keeps the moment
        prompts.append(model.asked[0].prompt)
    assert prompts[0] == prompts[1]
    assert "k8s, now (after the alert):" in prompts[0] and "changes, now (after the alert):" in prompts[0]
