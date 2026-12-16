"""The investigation's first half, without an LLM (Part B §B5.2, step 9.3, ADR 0024 decision 1): after triage, the
dependency analysis and five specialists collect evidence with **fixed queries chosen by code**. 9.4's LLM then forms
and checks hypotheses from it.

    triage → dependency_analysis → metrics · logs · traces · k8s · changes (in parallel) → gather

- **dependency_analysis:** Jaeger's links of the alert's last 15 minutes as a graph (app/dependencies.py) and which
  services fail: named in the detector's top signals, or beyond B3's SLOs (p95 300 ms, 5xx 1 %, the same PromQL as
  the SLO alert rules). From these the blast radius and the root candidates. The **targets**, the services the
  specialists look at, are the root candidates first, then the alerting services: at most 3.
- **metrics:** the detector's own features (ml/anomaly-detector export.py --list) for all services at once
  (`sum by (job)`), so each answer also shows the healthy services to compare with.
- **logs / traces:** each target's errors grouped by pattern (Loki) and its failing traces (Jaeger).
- **k8s:** every pod of opspilot-apps (Redis included: it emits no traces, so only here can C09 show), the events,
  and the log of a target's container before its last restart.
- **changes:** each target's rollout history (the chaos faults are Deployment changes: an env var, an image) and the
  repository's commits.

Metrics, logs and traces are asked at the end of the alert's window, not "now": the evidence describes the alarm,
and a replay gets the same answers. Kubernetes and GitHub keep their own history (restarts, events, revisions).
Every answer becomes an `Evidence` item with the exact query and the tool's answer (`detail`); a failed call too
("no answer: ..."), so a missing source is visible instead of silent.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from langgraph.runtime import Runtime

from app.dependencies import Link, analyse
from app.llm import Guarded
from app.state import Alert, Evidence, IncidentState, TimelineEntry
from app.tools import ToolAnswer, Tools
from mcp_servers.common import iso

WINDOW_MIN = 15  # B5.2: "the last 15 min of Jaeger spans"; logs and traces of the same window
MAX_TARGETS = 3  # services the specialists look at in one round
SLO_ERROR_SHARE = 0.01  # B3: error rate < 1 %
SLO_P95_S = 0.3  # B3: p95 latency < 300 ms

Source = Literal["logs", "metrics", "traces", "changes", "k8s", "memory"]

_NS = 'namespace="opspilot-apps"'
_HTTP = f'{_NS}, uri!~"/actuator.*"'
_REQUESTS = f"sum by (job) (rate(http_server_requests_seconds_count{{{_HTTP}}}[5m]))"
REQUESTS = _REQUESTS  # the same query for the dashboard's service health (app/health.py)
SLO_ERRORS = (  # "or 0 * …": a service without any 5xx shows 0 %, so an empty answer never stands for "no errors"
    f'(sum by (job) (rate(http_server_requests_seconds_count{{{_HTTP}, status=~"5.."}}[5m])) or 0 * {_REQUESTS})'
    f" / {_REQUESTS}"
)
SLO_LATENCY = f"histogram_quantile(0.95, sum by (job, le) (rate(http_server_requests_seconds_bucket{{{_HTTP}}}[5m])))"
METRICS: list[tuple[str, str]] = [  # (what it is, PromQL for every service at once)
    ("requests per second", _REQUESTS),
    (
        "container restarts in 15 min",
        f"sum by (container) (increase(kube_pod_container_status_restarts_total{{{_NS}}}[15m]))",
    ),
    ("pods available", f"sum by (deployment) (kube_deployment_status_replicas_available{{{_NS}}})"),
    ("CPU cores", f'sum by (container) (rate(container_cpu_usage_seconds_total{{{_NS}, container!=""}}[5m]))'),
    ("memory in use (bytes)", f'sum by (container) (container_memory_working_set_bytes{{{_NS}, container!=""}})'),
    ("JVM heap (bytes)", f'sum by (job) (jvm_memory_used_bytes{{{_NS}, area="heap"}})'),
    ("share of time in GC pauses", f"sum by (job) (rate(jvm_gc_pause_seconds_sum{{{_NS}}}[5m]))"),
    ("database connections in use", f"sum by (job) (hikaricp_connections_active{{{_NS}}})"),
    (
        "wait for a database connection (s)",
        f"sum by (job) (rate(hikaricp_connections_acquire_seconds_sum{{{_NS}}}[5m]))"
        f" / sum by (job) (rate(hikaricp_connections_acquire_seconds_count{{{_NS}}}[5m]))",
    ),
    # The exporter says -1 for a partition with no committed offset yet ("unknown"): left out, not summed
    ("Kafka consumer lag (messages)", "sum by (consumergroup) (kafka_consumergroup_lag >= 0)"),
    ("outbox backlog (events not yet sent)", f"sum by (job) (outbox_backlog_events{{{_NS}}})"),
    ("open circuit breakers", f'sum by (job, name) (resilience4j_circuitbreaker_state{{{_NS}, state!="closed"}})'),
]


@dataclass(frozen=True)
class Context:
    """What the nodes get besides the state (LangGraph's runtime context: never saved in a checkpoint)."""

    tools: Tools | None = None  # None: no investigation (local runs without the tool servers, 9.1's tests)
    llm: Guarded | None = None  # None: the investigation stops at the evidence (no GEMINI_API_KEY), as in 9.3
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


# ── When ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def should_investigate(state: IncidentState, tools: Tools | None) -> bool:
    """On the incident's first alert, and again only if an alert brings a service no round has looked at."""
    return tools is not None and not set(state.affected_services) <= set(state.investigated)


def anchor(state: IncidentState) -> datetime:
    """The moment the evidence describes: the end of the newest alert's window."""
    return max(a.payload.window_end for a in state.alerts)


def targets_of(state: IncidentState) -> list[str]:
    return list(dict.fromkeys([*state.root_candidates, *state.affected_services]))[:MAX_TARGETS]


# ── Nodes ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def dependency_analysis(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools = _tools(runtime)
    at = anchor(state)
    links_answer = tools.call("jaeger", "service_dependencies", {"minutes": WINDOW_MIN, "end": iso(at)})
    errors = tools.call("prometheus", "query_promql", {"query": SLO_ERRORS, "at": iso(at)})
    latency = tools.call("prometheus", "query_promql", {"query": SLO_LATENCY, "at": iso(at)})

    links = [Link(e["caller"], e["callee"], int(e["calls"])) for e in links_answer.data.get("edges", [])]
    failing = failing_services(state.alerts, errors, latency)
    result = analyse(links, state.affected_services, failing)
    new_state = state.model_copy(update={"root_candidates": result.root_candidates})
    targets = targets_of(new_state)

    seen = {e.data_ref for e in state.evidence}
    evidence = [e for e in (_alert_evidence(a) for a in state.alerts) if e.data_ref not in seen]
    graph_line = f"{len(result.services)} services, {len(links)} links"
    if result.cycles:
        graph_line += "; calling each other in a circle: " + "; ".join(", ".join(c) for c in result.cycles)
    evidence += [
        evidence_of("traces", links_answer, at, f"who calls whom, last {WINDOW_MIN} min: {graph_line}"),
        evidence_of("metrics", errors, at, f"share of 5xx answers (SLO < 1 %): {_series_line(errors, pct=True)}"),
        evidence_of("metrics", latency, at, f"p95 latency in s (SLO < 0.3): {_series_line(latency)}"),
    ]
    failing_line = ", ".join(f"{s} ({x:.3g}×)" for s, x in sorted(failing.items(), key=lambda i: -i[1])) or "none"
    summary = (
        f"failing: {failing_line}; root candidates: {', '.join(result.root_candidates)}; "
        f"blast radius: {', '.join(result.blast_radius)}; looking at: {', '.join(targets)}"
    )
    return {
        "status": "investigating",
        "blast_radius": result.blast_radius,
        "root_candidates": result.root_candidates,
        "investigated": list(dict.fromkeys([*state.investigated, *state.affected_services, *targets])),
        "evidence": evidence,
        "step_count": 1,
        "timeline": [TimelineEntry(at=runtime.context.clock(), step="dependency_analysis", summary=summary)],
    }


def metrics_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at = _tools(runtime), anchor(state)
    evidence = []
    for what, query in METRICS:
        answer = tools.call("prometheus", "query_promql", {"query": query, "at": iso(at)})
        evidence.append(evidence_of("metrics", answer, at, f"{what}: {_series_line(answer)}"))
    return _done("metrics_agent", evidence, runtime)


def logs_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at = _tools(runtime), anchor(state)
    evidence = []
    for service in targets_of(state):
        answer = tools.call("loki", "top_errors", {"service": service, "minutes": WINDOW_MIN, "end": iso(at)})
        groups = answer.data.get("groups", [])
        if groups:
            top = groups[0]
            line = (
                f"{service}: {len(groups)} kinds of error/warning in {WINDOW_MIN} min ({answer.data.get('scanned')} "
                f"lines); most often ×{top['count']}: {top.get('exception') or top['pattern']}"
            )
        else:
            line = f"{service}: no error or warning lines in {WINDOW_MIN} min"
        evidence.append(evidence_of("logs", answer, at, line))
    return _done("logs_agent", evidence, runtime)


def traces_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at = _tools(runtime), anchor(state)
    evidence = []
    for service in targets_of(state):
        args = {"service": service, "minutes": WINDOW_MIN, "limit": 5, "end": iso(at)}
        answer = tools.call("jaeger", "find_error_traces", args)
        traces = answer.data.get("traces", [])
        failures = [f for t in traces for f in t.get("failures", [])]
        if failures:
            first = failures[0]
            line = (
                f"{service}: {len(traces)} failing traces in {WINDOW_MIN} min; e.g. {first['service']} "
                f"{first['operation']}: {first.get('message') or 'status ERROR'}"
            )
        else:
            line = f"{service}: no failing traces in {WINDOW_MIN} min"
        evidence.append(evidence_of("traces", answer, at, line))
    return _done("traces_agent", evidence, runtime)


def k8s_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at, now = _tools(runtime), anchor(state), runtime.context.clock()
    pods = tools.call("kubernetes", "get_pods", {})
    events = tools.call("kubernetes", "get_events", {"minutes": 30})
    evidence = [
        evidence_of("k8s", pods, at, _pods_line(pods), now),
        evidence_of("k8s", events, at, _events_line(events), now),
    ]
    targets = set(targets_of(state))
    restarted = [p for p in pods.data.get("pods", []) if p.get("app") in targets and p.get("restarts", 0) > 0][:2]
    for pod in restarted:
        answer = tools.call("kubernetes", "get_logs", {"pod": pod["name"], "previous": True, "tail": 30})
        lines = answer.data.get("lines", [])
        last = lines[-1] if lines else "(empty)"
        line = f"{pod['name']} before its last restart, last line: {last}"
        evidence.append(evidence_of("k8s", answer, at, line, now))
    return _done("k8s_agent", evidence, runtime)


def changes_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at, now = _tools(runtime), anchor(state), runtime.context.clock()
    evidence = []
    for service in targets_of(state):
        answer = tools.call("kubernetes", "rollout_history", {"deployment": service})
        evidence.append(evidence_of("changes", answer, at, _rollout_line(service, answer), now))
    commits = tools.call("github", "recent_commits", {"hours": 24, "limit": 10})
    listed = commits.data.get("commits", [])
    line = (
        f"{len(listed)} commits on main in 24 h, newest: {listed[0]['title']} ({listed[0]['sha']}, {listed[0]['time']})"
        if listed
        else "no commits on main in 24 h"
    )
    evidence.append(evidence_of("changes", commits, at, line, now))
    return _done("changes_agent", evidence, runtime)


def gather(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Where the five specialists meet; the LLM's reasoning (app/reasoning.py) continues from here."""
    by_source: dict[str, int] = {}
    for item in state.evidence:
        by_source[item.source] = by_source.get(item.source, 0) + 1
    failed = sum(1 for item in state.evidence if item.summary.startswith("no answer"))
    parts = ", ".join(f"{source} {n}" for source, n in sorted(by_source.items()))
    summary = f"{len(state.evidence)} pieces of evidence ({parts}); {failed} calls without an answer"
    return {"step_count": 1, "timeline": [TimelineEntry(at=runtime.context.clock(), step="gather", summary=summary)]}


SPECIALISTS = {
    "metrics_agent": metrics_agent,
    "logs_agent": logs_agent,
    "traces_agent": traces_agent,
    "k8s_agent": k8s_agent,
    "changes_agent": changes_agent,
}


# ── Helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def failing_services(alerts: Iterable[Alert], errors: ToolAnswer, latency: ToolAnswer) -> dict[str, float]:
    """Each failing service and how far out of the ordinary (×): the detector's ratio for each service its top
    signals name (a signal may name another service than the alert's), or how many times over its SLO."""
    failing: dict[str, float] = {}

    def worse(service: str, factor: float) -> None:
        failing[service] = max(failing.get(service, 0.0), factor)

    for alert in alerts:
        for signal in alert.payload.top_signals:
            worse(signal.column.split(".", 1)[0], signal.ratio)
    for answer, limit in ((errors, SLO_ERROR_SHARE), (latency, SLO_P95_S)):
        for series in answer.data.get("series", []):
            value = _number(series.get("last"))
            job = series.get("labels", {}).get("job")
            if job and value is not None and value > limit:
                worse(job, value / limit)
    return failing


def _tools(runtime: Runtime[Context]) -> Tools:
    tools = runtime.context.tools
    if tools is None:  # the route after triage checks this first: here it would be a bug
        raise RuntimeError("an investigation node ran without tools")
    return tools


def _done(step: str, evidence: list[Evidence], runtime: Runtime[Context]) -> dict[str, Any]:
    lines = [e.summary for e in evidence]
    summary = f"{len(evidence)} pieces of evidence: " + " | ".join(lines)
    return {
        "evidence": evidence,
        "step_count": 1,
        "timeline": [TimelineEntry(at=runtime.context.clock(), step=step, summary=summary[:600])],
    }


def evidence_of(
    source: Source, answer: ToolAnswer, anchor: datetime, summary: str, timestamp: datetime | None = None
) -> Evidence:
    """`anchor`: the alert's moment the round looks at; `timestamp`: when the data is from, if not that (Kubernetes and
    GitHub answer for "now"). The id comes from the question and the anchor: a replay of the round gets the same."""
    digest = hashlib.sha1(f"{answer.query}@{iso(anchor)}".encode()).hexdigest()[:8]
    return Evidence(
        source=source,
        summary=summary if answer.ok else f"no answer: {answer.text[:200]}",
        query=answer.query,
        data_ref=f"{source}:{digest}",
        timestamp=timestamp or anchor,
        detail=answer.text,
    )


def _alert_evidence(alert: Alert) -> Evidence:
    p = alert.payload
    signals = ", ".join(f"{s.column} {s.ratio:.3g}× its normal error" for s in p.top_signals)
    return Evidence(
        source="metrics",
        summary=f"the detector ({p.model_version}) alarmed on {p.service}, "
        f"score {p.score:.3g} > {p.threshold:.3g}: {signals}",
        query=f"opspilot.incidents eventId={alert.event_id}",
        data_ref=f"alert:{alert.event_id[:8]}",
        timestamp=p.window_end,
        detail=p.model_dump_json(by_alias=True),
    )


def _number(raw: object) -> float | None:
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if value != value else value  # NaN (0/0: no traffic) is no number


def _series_line(answer: ToolAnswer, pct: bool = False) -> str:
    if not answer.ok:
        return "no answer"
    parts = []
    for s in answer.data.get("series", [])[:6]:
        labels = s.get("labels", {})
        name = "/".join(labels[k] for k in ("job", "container", "deployment", "consumergroup", "name") if k in labels)
        value = _number(s.get("last"))
        shown = "n/a" if value is None else (f"{value * 100:.3g} %" if pct else f"{value:.3g}")
        parts.append(f"{name or 'all'} {shown}")
    return ", ".join(parts) if parts else "no data"


def _pods_line(answer: ToolAnswer) -> str:
    if not answer.ok:
        return "no answer"
    every = answer.data.get("pods", [])
    pods = [p for p in every if p.get("phase") != "Succeeded"]  # a finished run-once pod (a helm test): 0/1 by design
    finished = f" ({len(every) - len(pods)} finished run-once pods left out)" if len(pods) < len(every) else ""
    troubled = [p for p in pods if p.get("waiting") or p.get("restarts", 0) or not _ready(p.get("ready", ""))]
    if not troubled:
        return f"all {len(pods)} pods in opspilot-apps ready, none restarted{finished}"
    shown = []
    for p in troubled[:5]:
        why = p.get("waiting") or p.get("last_exit") or p.get("phase")
        shown.append(f"{p['name']} {p.get('ready')} ready, {p.get('restarts', 0)} restarts ({why})")
    return f"{len(troubled)} of {len(pods)} pods not well{finished}: " + "; ".join(shown)


def _ready(ready: str) -> bool:
    have, _, want = ready.partition("/")
    return bool(want) and have == want


def _events_line(answer: ToolAnswer) -> str:
    if not answer.ok:
        return "no answer"
    warnings = [e for e in answer.data.get("events", []) if e.get("type") == "Warning"]
    if not warnings:
        return "no warning events in 30 min"
    shown = [f"{e['reason']} ×{e['count']} on {e['object']}" for e in warnings[:4]]
    return f"{len(warnings)} warning events in 30 min: " + "; ".join(shown)


def _rollout_line(service: str, answer: ToolAnswer) -> str:
    if not answer.ok:
        return "no answer"
    d = answer.data
    revisions = d.get("revisions", [])
    newest = revisions[0] if revisions else {}
    changes = "; ".join(newest.get("changes", [])) or "first revision"
    return (
        f"{service}: revision {d.get('revision')}, {d.get('ready')}/{d.get('replicas')} ready; "
        f"newest revision {newest.get('revision')} from {newest.get('created')}: {changes}"
    )
