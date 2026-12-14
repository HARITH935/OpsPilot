"""The investigation as a LangGraph graph (Part B §B5.2). Step 9.1 has only its first node:

    START → triage → END

9.3 adds dependency analysis and the specialists after triage, 9.4 the hypotheses and the verifier. Each incident is
one "thread" (thread_id = incident id): its state is saved after every node by the checkpointer, so a restarted pod
continues where it stopped instead of starting over.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph

from app import state as state_module
from app.state import Alert, IncidentState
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


def build_graph(checkpointer: BaseCheckpointSaver[Any]) -> Any:
    graph = StateGraph(IncidentState)
    graph.add_node("triage", triage)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", END)
    return graph.compile(checkpointer=checkpointer)


def config(incident_id: str) -> dict[str, Any]:
    """Which saved state a run reads and writes: the incident's thread."""
    return {"configurable": {"thread_id": incident_id}}


def run_alert(graph: Any, incident_id: str, alert: Alert) -> IncidentState:
    """One alert through the graph, on its incident's thread. For a new incident this starts the state; for one that
    joins, the reducer adds it to the alerts already there and triage looks at all of them again."""
    graph.invoke({"incident_id": incident_id, "alerts": [alert]}, config(incident_id))
    return current(graph, incident_id)


def current(graph: Any, incident_id: str) -> IncidentState:
    values = graph.get_state(config(incident_id)).values
    return IncidentState.model_validate(values)


def has_alert(graph: Any, incident_id: str, event_id: str) -> bool:
    """Has this alert already been through the graph? (A redelivered Kafka message must not count twice.)"""
    values = graph.get_state(config(incident_id)).values
    return any(a.event_id == event_id for a in values.get("alerts", []))
