"""The investigation as a LangGraph graph (Part B §B5.2):

    START → triage ─┬─ (nothing new to look at, or no tools; a plan waiting for approval → human_approval) → END
                    └─ dependency_analysis → metrics · logs · traces · k8s · changes (in parallel) → gather ─┐
      ┌──────────────────────────────────────────── (no LLM: no GEMINI_API_KEY) ─────────────────────────────┤→ END
      └→ hypotheses → verifier ─┬─ (checked once and confident / 3 probes / near 25 steps) → conclude → plan ┐
                                └─ (the look's first review, or best < 0.7) → probe → verifier ←──────────┘ │
      END ←─ (no action, or escalated) ─────────────────────────────────────────────────────────────────────┤
      END ←─ human_approval (an interrupt: waits for an admin's yes or no, 10.2) ←─ (an action) ←────────────┘
                   └─ (approved) → ‖ execute ─┬─ verify_recovery (an interrupt: the Remediator's verdict) ─┬→ postmortem
                                     ↑         ├─ verify_fix (an interrupt: the sandbox's verdict, 10.4) ──┤   → END
                                     └─────────┴─ (a fix that failed its tests: once more) / not carried out┘
      (10.3–10.5, app/execution.py: ‖ = the graph stops before execute; the Remediator thread continues it)
      With a memory (11.2) `recall_memory` sits between gather and hypotheses: runbook sections and earlier incidents
      become `memory` evidence the model may read (background only, never alone as support).
      Every ending of a diagnosed incident (no action, a rejection, after postmortem) passes `store_memory` (11.1,
      app/memory.py): an incident with an outcome is remembered, any other passes through unchanged.

triage runs for every alert (9.1); a look, the investigation (9.3, app/investigation.py) and then the LLM's reasoning
(9.4, app/reasoning.py), on the incident's first alert, and again when a later one brings a service no look has seen
or the alarms go on 5 minutes past the last look's moment: at most 3 looks, 25 steps each (9.7, ADR 0028).
Each incident is one "thread" (thread_id = incident id): its state is saved after every node by the checkpointer,
so a restarted pod continues where it stopped instead of starting over. The tool session and the LLM reach the
nodes as LangGraph's runtime context (investigation.Context), which is never saved. With a Langfuse tracer (9.5,
app/tracing.py) every alert's run is traced: a span per node, the tool calls and the model's questions inside them.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from app import state as state_module
from app.execution import (
    after_approval,
    after_execute,
    after_verify_fix,
    execute,
    remediating,
    verify_fix,
    verify_recovery,
)
from app.executor_client import Executor
from app.fixer import Fixer
from app.investigation import SPECIALISTS, Context, dependency_analysis, gather, settling, should_investigate
from app.llm import Guarded
from app.memory import Memory, recall_memory_node, store_memory_node
from app.postmortem import postmortem
from app.reasoning import after_gather, after_hypotheses, after_verifier, conclude, hypotheses, probe, verifier
from app.remediation import after_plan, human_approval, make_plan
from app.state import Alert, IncidentState
from app.tools import Tools
from app.tracing import TracedTools, Tracer
from app.triage import triage

# The only classes a saved checkpoint may turn back into objects. LangGraph's default still allows any class it finds
# named in a checkpoint (with a warning; to be blocked in a later version): whoever can write the checkpoint table
# could then make the agent create objects of their choosing. A short list closes that.
CHECKPOINT_TYPES = [
    (state_module.__name__, cls.__name__)
    for cls in (
        state_module.Alert,
        state_module.AnomalyDetected,
        state_module.Signal,
        state_module.Evidence,
        state_module.Hypothesis,
        state_module.RemediationPlan,
        state_module.TimelineEntry,
    )
]


def serializer() -> JsonPlusSerializer:
    """For every checkpointer the agent uses (Postgres in the cluster, in-memory in tests)."""
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)


def build_graph(
    checkpointer: BaseCheckpointSaver[Any], tracer: Tracer | None = None, memory: Memory | None = None
) -> Any:
    traced = (tracer or Tracer()).node  # a span around each node (or the node itself, without Langfuse)
    graph = StateGraph(IncidentState, context_schema=Context)
    graph.add_node("triage", traced("triage", triage))
    graph.add_node("dependency_analysis", traced("dependency_analysis", dependency_analysis))
    for name, node in SPECIALISTS.items():
        graph.add_node(name, traced(name, node))
    graph.add_node("gather", traced("gather", gather))
    for name, node in (("hypotheses", hypotheses), ("verifier", verifier), ("probe", probe), ("conclude", conclude)):
        graph.add_node(name, traced(name, node))
    graph.add_edge(START, "triage")
    graph.add_conditional_edges(
        "triage",
        _after_triage,
        ["dependency_analysis", "human_approval", "execute", "verify_recovery", "verify_fix", END],
    )
    for name in SPECIALISTS:
        graph.add_edge("dependency_analysis", name)  # five edges out of one node: LangGraph runs them in parallel
    graph.add_edge(list(SPECIALISTS), "gather")  # a list: gather waits for all five
    # 11.2: with a memory the way to the model leads through `recall_memory` (runbooks, earlier incidents as evidence)
    graph.add_node("recall_memory", recall_memory_node(memory, tracer))
    graph.add_edge("recall_memory", "hypotheses")
    to_model = "recall_memory" if memory is not None else "hypotheses"
    graph.add_conditional_edges("gather", after_gather, {"hypotheses": to_model, "conclude": "conclude", "end": END})
    graph.add_conditional_edges("hypotheses", after_hypotheses, ["verifier", "conclude"])
    graph.add_conditional_edges("verifier", after_verifier, ["probe", "conclude"])
    graph.add_edge("probe", "verifier")
    graph.add_node("plan", traced("plan", make_plan))
    graph.add_node("human_approval", traced("human_approval", human_approval))
    graph.add_edge("conclude", "plan")
    # 11.1: a diagnosis with an outcome is remembered. Not `traced`: it opens its own span only when it stores something
    graph.add_node("store_memory", store_memory_node(memory, tracer))
    graph.add_edge("store_memory", END)
    graph.add_conditional_edges("plan", after_plan, {"human_approval": "human_approval", "end": "store_memory"})
    graph.add_node("execute", traced("execute", execute))
    graph.add_node("verify_recovery", traced("verify_recovery", verify_recovery))
    graph.add_node("verify_fix", traced("verify_fix", verify_fix))
    graph.add_node("postmortem", traced("postmortem", postmortem))
    graph.add_conditional_edges("human_approval", after_approval, {"execute": "execute", "end": "store_memory"})
    graph.add_conditional_edges("execute", after_execute, ["verify_recovery", "verify_fix", "postmortem"])
    graph.add_edge("verify_recovery", "postmortem")
    graph.add_conditional_edges("verify_fix", after_verify_fix, ["execute", "postmortem"])  # execute: the retry
    graph.add_edge("postmortem", "store_memory")
    # A stop before execute, every time: the run that brings the admin's yes ends here (the gateway gives it 3 s), and
    # the Remediator continues it by running the graph on with no new input (ADR 0032 decision 7)
    return graph.compile(checkpointer=checkpointer, interrupt_before=["execute"])


def _after_triage(state: IncidentState, runtime: Runtime[Context]) -> str:
    # An approved plan being carried out: the alerts the trouble still raises join the incident and go back to the step
    # it waits at; they start no look, which would plan again while the fix is still taking (10.3, ADR 0032)
    if (waiting := remediating(state)) is not None:
        return waiting
    if runtime.context.tools is not None and settling(state, runtime.context.settle):
        return END  # 9.10: the first look waits; ConsumerLoop starts it when it is due (run_settled)
    if should_investigate(state, runtime.context.tools):
        return "dependency_analysis"
    # A plan waiting for an admin stays waiting when one more alert of the same trouble arrives: a run that
    # started at START would otherwise end at END and the question would be gone (10.2, ADR 0031). Only a new look
    # (above) replaces it, with its own newer plan.
    return "human_approval" if state.approval == "pending" else END


def config(incident_id: str) -> dict[str, Any]:
    """Which saved state a run reads and writes: the incident's thread."""
    return {"configurable": {"thread_id": incident_id}}


def run_alert(
    graph: Any,
    incident_id: str,
    alert: Alert,
    tools: Tools | None = None,
    llm: Guarded | None = None,
    tracer: Tracer | None = None,
    on_progress: Callable[[IncidentState], None] | None = None,
    settle: timedelta = timedelta(0),
) -> IncidentState:
    """One alert through the graph, on its incident's thread. For a new incident this starts the state; for one that
    joins, the reducer adds it to the alerts already there and triage looks at all of them again. With `tools` the
    graph may investigate (on the first alert, or when a new service alarms); with `llm` it then reasons. With a
    `tracer` the run is the root of an observation tree in the incident's Langfuse trace (the graph built with it).
    With `on_progress` it is called with the incident's state after every step of the graph (12.6: the incident's row
    and the cache follow the investigation instead of waiting for its end); the last call has the final state."""
    tracer = tracer or Tracer()
    if tools is not None and tracer.enabled:
        tools = TracedTools(tools, tracer)
    with tracer.alert(
        incident_id, alert.event_id, alert.payload.service, alert.model_dump(mode="json", by_alias=True)
    ) as root:
        context = Context(tools=tools, llm=llm, settle=settle)
        start = {"incident_id": incident_id, "alerts": [alert]}
        if on_progress is None:
            graph.invoke(start, config(incident_id), context=context)
        else:
            # stream_mode="values": the whole state after each step (the specialists, which run side by side, are one
            # step). Not read back from the checkpoint: LangGraph writes checkpoints in the background while the next
            # step already runs, so a read right after a step can still show the one before (found by a test)
            for values in graph.stream(start, config(incident_id), context=context, stream_mode="values"):
                on_progress(IncidentState.model_validate(values))
        state = current(graph, incident_id)
        root.update(output=outcome(state))
    return state


def run_settled(
    graph: Any,
    incident_id: str,
    at: datetime,
    tools: Tools,
    llm: Guarded | None = None,
    tracer: Tracer | None = None,
    on_progress: Callable[[IncidentState], None] | None = None,
) -> IncidentState:
    """A look whose wait is over (9.10: the first, or a later one no alarm started): no new alert, only the moment `at`
    it examines. All the alerts that arrived meanwhile are in the state, so it covers every service that alarmed."""
    tracer = tracer or Tracer()
    if tracer.enabled:
        tools = TracedTools(tools, tracer)
    with tracer.alert(incident_id, "a look that waited", "agent", {"at": at.isoformat()}) as root:
        start = {"incident_id": incident_id, "settled_at": at}
        context = Context(tools=tools, llm=llm)
        for values in graph.stream(start, config(incident_id), context=context, stream_mode="values"):
            if on_progress is not None:
                on_progress(IncidentState.model_validate(values))
        state = current(graph, incident_id)
        root.update(output=outcome(state))
    return state


def waiting_for_approval(graph: Any, incident_id: str) -> bool:
    """Is the incident's thread paused at the admin's question?"""
    return "human_approval" in graph.get_state(config(incident_id)).next


def resume_approval(
    graph: Any,
    incident_id: str,
    decision: str,
    by: str,
    tracer: Tracer | None = None,
    on_progress: Callable[[IncidentState], None] | None = None,
) -> IncidentState:
    """The admin's answer: the paused `human_approval` node returns it from `interrupt()` and the run finishes.
    `by` is who answered (the gateway's authenticated user), kept on the timeline."""
    tracer = tracer or Tracer()
    answer = Command(resume={"decision": decision, "by": by})
    with tracer.alert(incident_id, "decision", "agent", {"decision": decision, "by": by}):
        for values in graph.stream(answer, config(incident_id), context=Context(), stream_mode="values"):
            if on_progress is not None:
                on_progress(IncidentState.model_validate(values))
    return current(graph, incident_id)


def waiting_at(graph: Any, incident_id: str) -> tuple[str, ...]:
    """The steps the incident's thread is paused before (empty: its last run finished)."""
    return tuple(graph.get_state(config(incident_id)).next)


def continue_execution(
    graph: Any,
    incident_id: str,
    executor: Executor | None,
    tracer: Tracer | None = None,
    on_progress: Callable[[IncidentState], None] | None = None,
    fixer: Fixer | None = None,
) -> IncidentState:
    """Runs on from the stop before `execute` (no new input: None), with the executor (and, for a fix pull request,
    the fixer) in the context: the plan is carried out and the run pauses again at `verify_recovery` or `verify_fix`
    (or, if it couldn't be, ends after the postmortem)."""
    tracer = tracer or Tracer()
    context = Context(executor=executor, fixer=fixer)
    with tracer.alert(incident_id, "execute", "agent", {"incident_id": incident_id}):
        for values in graph.stream(None, config(incident_id), context=context, stream_mode="values"):
            if on_progress is not None:
                on_progress(IncidentState.model_validate(values))
    return current(graph, incident_id)


def resume_recovery(
    graph: Any,
    incident_id: str,
    verdict: dict[str, object],
    tracer: Tracer | None = None,
    on_progress: Callable[[IncidentState], None] | None = None,
    kind: str = "recovery",
) -> IncidentState:
    """A verdict for the step the run waits at: the recovery check's for `verify_recovery`, or (kind "fix") the
    sandbox's for `verify_fix`. The paused step returns it from `interrupt()`, and the run goes on."""
    tracer = tracer or Tracer()
    with tracer.alert(incident_id, kind, "agent", verdict):
        answer = Command(resume=verdict)
        for values in graph.stream(answer, config(incident_id), context=Context(), stream_mode="values"):
            if on_progress is not None:
                on_progress(IncidentState.model_validate(values))
    return current(graph, incident_id)


def outcome(state: IncidentState) -> dict[str, Any]:
    """Where an incident stands, in short (the root observation's output)."""
    root = state.root_cause
    return {
        "status": state.status,
        "severity": state.severity,
        "rootCause": f"{root.root_service}, {root.category} ({root.confidence:.2f})" if root else None,
        "steps": state.step_count,
        "tokens": state.token_usage,
        "probes": state.probes,
    }


def current(graph: Any, incident_id: str) -> IncidentState:
    values = graph.get_state(config(incident_id)).values
    return IncidentState.model_validate(values)


def has_alert(graph: Any, incident_id: str, event_id: str) -> bool:
    """Has this alert already been through the graph? (A redelivered Kafka message must not count twice.)"""
    values = graph.get_state(config(incident_id)).values
    return any(a.event_id == event_id for a in values.get("alerts", []))
