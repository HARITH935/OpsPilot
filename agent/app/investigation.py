"""The investigation's first half, without an LLM (Part B §B5.2, step 9.3, ADR 0024 decision 1): after triage, the
dependency analysis and five specialists collect evidence with **fixed queries chosen by code**. 9.4's LLM then forms
and checks hypotheses from it.

    triage → dependency_analysis → metrics · logs · traces · k8s · changes (in parallel) → gather

- **dependency_analysis:** Jaeger's links of the alert's last 15 minutes as a graph (app/dependencies.py) and which
  services fail: named in the detector's top signals, or beyond B3's SLOs (p95 300 ms, 5xx 1 %, the same PromQL as
  the SLO alert rules). From these the blast radius and the root candidates. The **targets**, the services the
  specialists look at, are the root candidates first, then the alerting services: at most 3.
- **metrics:** every metric of app/comparison.py for all services at once, now against before the trouble (9.10, ADR
  0039), a ranking of what changed most, and the heap over time. Since 9.9 (ADR 0035,
  app/signals.py) also each alarmed signal against its normal before the alarm: back to normal, recovering, or still
  out of normal; the ones still out keep "transient" off the table (`ongoing`).
- **logs / traces:** each target's errors grouped by pattern (Loki) and its failing traces (Jaeger), in two windows:
  the last 5 minutes and the 15 minutes before them (9.7). Normal background errors were blamed for faults in the
  first graded run; "new" or "×N before" on each line lets the model tell what started with the trouble.
- **k8s:** every pod of opspilot-apps (Redis included: it emits no traces, so only here can C09 show), the events,
  and the log of a target's container before its last restart.
- **changes:** every shop service's newest rollout: what it changed and when, against the alarm (9.10: all four, not
  only the targets), pods that started without a rollout, and the repository's commits.

Metrics, logs and traces are asked at the end of the alert's window, not "now": the evidence describes the alarm,
and a replay gets the same answers. An incident gets up to 3 such looks (9.7, ADR 0028): its first alert, an alert
from a service no look has seen, or alarms that go on past the last look's 5 minutes; since 9.8 (ADR 0030) also an
alarm after the newest look concluded "transient". An alarm that starts none of these gets its look 5 minutes after the
last one's moment (9.10, `due_at`). Kubernetes and GitHub keep
their own history (restarts, events, revisions).
Every answer becomes an `Evidence` item with the exact query and the tool's answer (`detail`); a failed call too
("no answer: ..."), so a missing source is visible instead of silent.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from langgraph.runtime import Runtime

from app.comparison import HEAP, HEAP_MIN, MEASURES, asked, biggest, heap_line, line, moves
from app.dependencies import Link, analyse
from app.executor_client import Executor
from app.fixer import Fixer
from app.llm import Guarded
from app.signals import band_end, columns_of, no_reading_line, ongoing, read
from app.state import Alert, Evidence, IncidentState, LookCause, TimelineEntry
from app.tools import ToolAnswer, Tools
from mcp_servers.common import ToolError, iso, parse_time

WINDOW_MIN = 15  # B5.2: "the last 15 min of Jaeger spans": the dependency graph's window
RECENT_MIN = 5  # 9.7: logs and traces of the last 5 min, the trouble's own (the alert comes 1-2 min into a fault)...
BEFORE_MIN = 15  # ... and of the 15 min before them: what was there already
RECENT = timedelta(minutes=RECENT_MIN)
TRACE_LIMIT = 20  # failing traces counted per window: "20" means 20 or more
ERROR_GROUPS = 30  # error patterns listed per window (the tool's most): a pattern beyond them would look "new"
MAX_TARGETS = 3  # services the specialists look at in one look
MAX_LOOKS = 3  # 9.7: looks per incident
RELOOK = RECENT  # alarms that go on this long after the last look's moment: its "last 5 minutes" are over
SHOP = ("api-gateway", "order-service", "inventory-service", "payment-service")  # whose rollouts are always asked
SLO_ERROR_SHARE = 0.01  # B3: error rate < 1 %
SLO_P95_S = 0.3  # B3: p95 latency < 300 ms

Source = Literal["logs", "metrics", "traces", "changes", "k8s", "memory"]

_NS = 'namespace="opspilot-apps"'
_HTTP = f'{_NS}, uri!~"/actuator.*"'


def slo_queries(window: str) -> tuple[str, str, str]:
    """Requests per second, the share of 5xx and the p95 latency of every service, each over `window` (PromQL)."""
    requests = f"sum by (job) (rate(http_server_requests_seconds_count{{{_HTTP}}}[{window}]))"
    errors = (  # "or 0 * …": a service without any 5xx shows 0 %, so an empty answer never stands for "no errors"
        f'(sum by (job) (rate(http_server_requests_seconds_count{{{_HTTP}, status=~"5.."}}[{window}])) '
        f"or 0 * {requests}) / {requests}"
    )
    latency = (
        f"histogram_quantile(0.95, sum by (job, le) (rate(http_server_requests_seconds_bucket{{{_HTTP}}}[{window}])))"
    )
    return requests, errors, latency


# Over 5 minutes for the investigation and the dashboard: a fault that comes and goes still shows. The recovery check
# looks at a shorter span (app/recovery.py): errors a fix has ended would stay in a 5-minute rate for 5 minutes.
_REQUESTS, SLO_ERRORS, SLO_LATENCY = slo_queries("5m")
REQUESTS = _REQUESTS  # the same query for the dashboard's service health (app/health.py)


@dataclass(frozen=True)
class Context:
    """What the nodes get besides the state (LangGraph's runtime context: never saved in a checkpoint)."""

    tools: Tools | None = None  # None: no investigation (local runs without the tool servers, 9.1's tests)
    llm: Guarded | None = None  # None: the investigation stops at the evidence (no GEMINI_API_KEY), as in 9.3
    executor: Executor | None = (
        None  # 10.3: the pod that may change the cluster; None: approved plans aren't carried out
    )
    fixer: Fixer | None = None  # 10.4: writes an approved fix pull request's files; None: such plans go to a human
    settle: timedelta = timedelta(0)  # 9.10: how long the first look waits after the first alarm (0: no clock looks)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


# ── When ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def should_investigate(state: IncidentState, tools: Tools | None) -> bool:
    return look_cause(state, tools) is not None


def look_cause(state: IncidentState, tools: Tools | None) -> LookCause | None:
    """Why the incident gets a look now, or None. A look on its first alert; a later one when an alert brings a
    service no look has seen; when the newest look concluded "transient" (9.8: healed by itself, so an alarm after it
    contradicts it; in the second graded run C08's fault alarmed 1.5 min after a false alarm's "transient" and got no
    look); or when the alarms go on: an alert whose window ends RELOOK or more after the last look's moment, so its
    "last 5 minutes" no longer overlap (9.7). At most MAX_LOOKS. Event time, not the clock: a replay decides the same.
    Since 9.10 (ADR 0039) the last look waits for alarms RELOOK after the one before, whatever the cause: in the fifth
    graded run C04 and C07 had used all three within 2 minutes of the fault, before anything had built up.
    (9.8 also held every later look back for 60 s; withdrawn after the third graded run, where it cost C03 its root
    service: ADR 0030 addendum 2.)"""
    if tools is None or state.looks >= MAX_LOOKS or echo(state):
        return None
    if state.look_at is None:
        return "first_alert"
    if state.looks == MAX_LOOKS - 1 and anchor(state) < state.look_at + RELOOK:
        return None  # 9.10: the last look is kept for trouble that goes on
    if not set(state.affected_services) <= set(state.investigated):
        return "new_service"
    if healed(state):
        return "after_transient"
    return "alarms_went_on" if anchor(state) >= state.look_at + RELOOK else None


def echo(state: IncidentState) -> bool:
    """An alarm that only repeats a fault the agent's fix has ended (10.6, ADR 0032 addendum 3): the approved plan was
    judged recovered, and the newest alert's window began before that verdict. The detector scores 10 minutes at a
    time, so for 10 minutes after a fix it still sees the fault. Such an alert joins the incident and starts no look.
    In the acceptance run one cost C05 a look of 131k tokens and set its status back from "resolved". An alarm whose
    window lies wholly after the verdict is new trouble, and it gets a look."""
    if state.recovered is not True or not state.alerts:
        return False
    verdicts = [e.at for e in state.timeline if e.step == "verify_recovery"]
    newest = max(state.alerts, key=lambda a: a.payload.window_end)
    return bool(verdicts) and newest.payload.window_start < verdicts[-1]


def healed(state: IncidentState) -> bool:
    """The newest look's conclusion: a disruption that healed by itself and does not continue."""
    return state.status == "diagnosed" and state.root_cause is not None and state.root_cause.category == "transient"


def used_up_at(state: IncidentState) -> datetime | None:
    """The last look's moment, if the incident has finished all its looks and they ended in "healed by itself" with
    nothing to do (ADR 0046); else None. An alarm about a later moment contradicts that, and here nobody would look at
    it any more. A plan that waits, runs or has run keeps its alarms: they belong to that repair."""
    finished = len(state.concluded) >= MAX_LOOKS
    nothing_to_do = state.plan is None or state.plan.action == "NO_ACTION"
    return state.look_at if finished and healed(state) and nothing_to_do else None


def cause_line(state: IncidentState, cause: LookCause) -> str:
    """Why this look began, in words, for the timeline."""
    match cause:
        case "first_alert":
            return "the first alert"
        case "new_service":
            new = [s for s in state.affected_services if s not in state.investigated]
            return f"a service no look has seen alarmed ({', '.join(new)})"
        case "after_transient":
            return f'an alarm after look {state.looks} concluded "transient"'
        case "alarms_went_on" if wait_over(state):
            return f"an alarm came after look {state.looks}, and {RECENT_MIN} min have passed since its moment"
        case "alarms_went_on":
            return f"the alarms went on {RECENT_MIN} min past look {state.looks}'s moment"


def anchor(state: IncidentState) -> datetime:
    """The moment the evidence describes: the end of the newest alert's window, or (9.10) the end of the wait before
    a look if that is later."""
    moments = [a.payload.window_end for a in state.alerts]
    return max([*moments, state.settled_at] if state.settled_at else moments)


def due_at(state: IncidentState, settle: timedelta) -> datetime | None:
    """When the clock starts the next look, if no alarm does before; None: it doesn't. Event time, so a replay looks
    at the same moment. A `settle` of 0 switches this off: then only alarms start looks.

    - The first look: `settle` after the first alarm.
    - A later one (9.10, ADR 0039 addendum 4): RELOOK after the newest look, if an alarm came after that look and
      started none. Until then only one more alarm, 5 minutes on, could start it. In the sixth graded run C07's fault
      alarmed 90 s after look 2, no alarm followed, and nobody looked during the fault. Still at most MAX_LOOKS."""
    if settle <= timedelta(0) or not state.alerts:
        return None
    if settling(state, settle):
        return min(a.payload.window_end for a in state.alerts) + settle
    if state.look_at is None or state.looks >= MAX_LOOKS or echo(state):
        return None
    newest = max(a.payload.window_end for a in state.alerts)
    return state.look_at + RELOOK if newest > state.look_at else None


def wait_over(state: IncidentState) -> bool:
    """Did the clock start this run, not an alert? `settled_at` is then later than anything a look has examined."""
    return state.settled_at is not None and (state.look_at is None or state.settled_at > state.look_at)


def settling(state: IncidentState, settle: timedelta) -> bool:
    """Is the incident still waiting for its first look? (9.10, ADR 0039 addendum 1: a minute into a fault a leak has
    not climbed and a queue has not grown; in the first Gemini-off run C02, C11 and C12 were looked at too early.)"""
    return state.looks == 0 and settle > timedelta(0) and state.settled_at is None


def targets_of(state: IncidentState) -> list[str]:
    return list(dict.fromkeys([*state.root_candidates, *state.affected_services]))[:MAX_TARGETS]


# ── Nodes ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def dependency_analysis(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools = _tools(runtime)
    cause = look_cause(state, tools) or "first_alert"  # only reached when there is one (graph._after_triage)
    why = f"look {state.looks + 1}, because {cause_line(state, cause)}"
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
        f"{why}: failing: {failing_line}; root candidates: {', '.join(result.root_candidates)}; "
        f"blast radius: {', '.join(result.blast_radius)}; looking at: {', '.join(targets)}"
    )
    return {
        "status": "investigating",
        # a new look (9.7): its own steps, probes and (9.8) tokens; what came before it is the earlier looks'
        "looks": state.looks + 1,
        "look_at": at,
        "look_step": state.step_count,
        "look_evidence": len(state.evidence),
        "look_tokens": state.token_usage,
        "look_cause": cause,
        # Every later look is started by an alarm, whatever its cause is called (ADR 0045). Once true it stays: in C03
        # on 2026-12-29 the looks said "transient", "resource_saturation", "transient"
        "came_back": state.came_back or healed(state),
        "probes": 0,
        "next_check": "",
        "alternative": "",
        "blast_radius": result.blast_radius,
        "root_candidates": result.root_candidates,
        "investigated": list(dict.fromkeys([*state.investigated, *state.affected_services, *targets])),
        "evidence": evidence,
        "step_count": 1,
        "timeline": [TimelineEntry(at=runtime.context.clock(), step="dependency_analysis", summary=summary)],
    }


def metrics_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at = _tools(runtime), anchor(state)
    compared, every = [], []  # 9.10: each metric now against before the trouble
    for measure in MEASURES:
        query = asked(measure, at, band_end(state.alerts))
        answer = tools.call("prometheus", "query_promql", {"query": query, "at": iso(at)})
        compared.append(evidence_of("metrics", answer, at, line(measure, answer)))
        every += moves(measure, answer)
    heap = tools.call("prometheus", "query_range", {"query": HEAP, "minutes": HEAP_MIN, "end": iso(at)})
    evidence = [_ranking(biggest(every), at), *compared, evidence_of("metrics", heap, at, heap_line(heap))]
    readings = []  # 9.9: each alarmed signal before, at its farthest and at the alarm's end
    for column in columns_of(state.alerts):
        answers, reading = read(tools, column, at, band_end(state.alerts))
        told = reading.line() if reading else no_reading_line(column, answers)
        evidence.append(_joined(answers, at, told))
        if reading:
            readings.append(reading)
    return {**_done("metrics_agent", evidence, runtime), "ongoing": ongoing(readings)}


def logs_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at = _tools(runtime), anchor(state)
    evidence = []
    for service in targets_of(state):
        now = tools.call("loki", "top_errors", {"service": service, "minutes": RECENT_MIN, "end": iso(at)})
        args = {"service": service, "minutes": BEFORE_MIN, "limit": ERROR_GROUPS, "end": iso(at - RECENT)}
        before = tools.call("loki", "top_errors", args)
        evidence.append(evidence_of("logs", now, at, _errors_now(service, now, before)))
        evidence.append(evidence_of("logs", before, at, _errors_before(service, before), at - RECENT))
    return _done("logs_agent", evidence, runtime)


def traces_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at = _tools(runtime), anchor(state)
    evidence = []
    for service in targets_of(state):
        args = {"service": service, "minutes": RECENT_MIN, "limit": TRACE_LIMIT, "end": iso(at)}
        now = tools.call("jaeger", "find_error_traces", args)
        args = {"service": service, "minutes": BEFORE_MIN, "limit": TRACE_LIMIT, "end": iso(at - RECENT)}
        before = tools.call("jaeger", "find_error_traces", args)
        evidence.append(evidence_of("traces", now, at, _traces_now(service, now, before)))
        evidence.append(evidence_of("traces", before, at, _traces_before(service, before), at - RECENT))
    return _done("traces_agent", evidence, runtime)


def k8s_agent(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, at, now = _tools(runtime), anchor(state), runtime.context.clock()
    pods = tools.call("kubernetes", "get_pods", {})
    events = tools.call("kubernetes", "get_events", {"minutes": 30})
    evidence = [
        evidence_of("k8s", pods, at, _pods_line(pods, at), now),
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
    # 9.10: every shop service's, the targets first: C06's cause was a setting of a service that wasn't a target
    targets = targets_of(state)
    for service in dict.fromkeys([*(s for s in targets if s in SHOP), *SHOP]):
        answer = tools.call("kubernetes", "rollout_history", {"deployment": service})
        pods = tools.call("kubernetes", "get_pods", {"app": service}).data.get("pods", [])  # to compare the times
        evidence.append(evidence_of("changes", answer, at, _rollout_line(service, answer, at, pods), now))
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


def _errors_now(service: str, now: ToolAnswer, before: ToolAnswer) -> str:
    """The last minutes' error patterns, each marked "new" or with its count in the window before (if that answered)."""
    groups = now.data.get("groups", [])
    if not groups:
        return f"{service}: no error or warning lines in the last {RECENT_MIN} min"
    earlier = {g.get("pattern"): g.get("count") for g in before.data.get("groups", [])} if before.ok else None

    def told(group: dict[str, Any]) -> str:
        name = group.get("exception") or group.get("pattern")
        if earlier is None:
            return f"×{group.get('count')} {name}"
        was = earlier.get(group.get("pattern"))
        return f"×{group.get('count')} {name} ({'new' if was is None else f'×{was} in the {BEFORE_MIN} min before'})"

    shown = "; ".join(told(g) for g in groups[:3])
    return (
        f"{service}: {len(groups)} kinds of error/warning in the last {RECENT_MIN} min "
        f"({now.data.get('scanned')} lines): {shown}"
    )


def _errors_before(service: str, before: ToolAnswer) -> str:
    groups = before.data.get("groups", [])
    if not groups:
        return f"{service}, the {BEFORE_MIN} min before: no error or warning lines"
    top = groups[0]
    return (
        f"{service}, the {BEFORE_MIN} min before: {len(groups)} kinds of error/warning ({before.data.get('scanned')} "
        f"lines); most often ×{top.get('count')}: {top.get('exception') or top.get('pattern')}"
    )


def _failures(answer: ToolAnswer) -> list[dict[str, Any]]:
    return [f for t in answer.data.get("traces", []) for f in t.get("failures", []) if isinstance(f, dict)]


def _trace_count(answer: ToolAnswer) -> str:
    """How many failing traces: those listed and those the 4 KB cut left out; the limit means "at least"."""
    n = len(answer.data.get("traces", [])) + int(answer.data.get("omitted", 0) or 0)
    return f"{n} or more" if n >= TRACE_LIMIT else str(n)


def _traces_now(service: str, now: ToolAnswer, before: ToolAnswer) -> str:
    failures = _failures(now)
    then = f" ({_trace_count(before)} in the {BEFORE_MIN} min before)" if before.ok else ""
    if not failures:
        return f"{service}: no failing traces in the last {RECENT_MIN} min{then}"
    first = failures[0]
    key = (first.get("service"), first.get("operation"), first.get("message"))
    seen = {(f.get("service"), f.get("operation"), f.get("message")) for f in _failures(before)}
    mark = "" if not before.ok else (" (also before)" if key in seen else " (new)")
    return (
        f"{service}: {_trace_count(now)} failing traces in the last {RECENT_MIN} min{then}; "
        f"e.g. {first.get('service')} {first.get('operation')}: {first.get('message') or 'status ERROR'}{mark}"
    )


def _traces_before(service: str, before: ToolAnswer) -> str:
    failures = _failures(before)
    if not failures:
        return f"{service}, the {BEFORE_MIN} min before: no failing traces"
    first = failures[0]
    return (
        f"{service}, the {BEFORE_MIN} min before: {_trace_count(before)} failing traces; e.g. {first.get('service')} "
        f"{first.get('operation')}: {first.get('message') or 'status ERROR'}"
    )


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


def ref_of(source: Source, query: str, anchor: datetime) -> str:
    """An item's id, from the question and the moment the look examines: a replay of the look gets the same."""
    return f"{source}:{hashlib.sha1(f'{query}@{iso(anchor)}'.encode()).hexdigest()[:8]}"


def evidence_of(
    source: Source, answer: ToolAnswer, anchor: datetime, summary: str, timestamp: datetime | None = None
) -> Evidence:
    """`anchor`: the alert's moment the round looks at; `timestamp`: when the data is from, if not that (Kubernetes and
    GitHub answer for "now")."""
    return Evidence(
        source=source,
        summary=summary if answer.ok else f"no answer: {answer.text[:200]}",
        query=answer.query,
        data_ref=ref_of(source, answer.query, anchor),
        timestamp=timestamp or anchor,
        detail=answer.text,
    )


def _joined(answers: list[ToolAnswer], anchor: datetime, summary: str) -> Evidence:
    """One piece of evidence from several calls that answer one question together (9.9: a signal's two queries):
    their exact calls and answers joined, one id to cite."""
    query = " + ".join(a.query for a in answers)
    digest = hashlib.sha1(f"{query}@{iso(anchor)}".encode()).hexdigest()[:8]
    return Evidence(
        source="metrics",
        summary=summary,
        query=query,
        data_ref=f"metrics:{digest}",
        timestamp=anchor,
        detail="\n".join(a.text for a in answers),
    )


def _ranking(summary: str, anchor: datetime) -> Evidence:
    """The biggest changes of all metrics (9.10): no question of its own, computed from the metrics' answers."""
    query = "compared: every metric of this look, now and before the trouble"
    return Evidence(
        source="metrics",
        summary=summary,
        query=query,
        data_ref=f"metrics:{hashlib.sha1(f'{query}@{iso(anchor)}'.encode()).hexdigest()[:8]}",
        timestamp=anchor,
        detail="computed from the metrics' answers",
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


def _pods_line(answer: ToolAnswer, at: datetime) -> str:
    if not answer.ok:
        return "no answer"
    every = answer.data.get("pods", [])
    pods = [p for p in every if p.get("phase") != "Succeeded"]  # a finished run-once pod (a helm test): 0/1 by design
    finished = f" ({len(every) - len(pods)} finished run-once pods left out)" if len(pods) < len(every) else ""
    young = [(p["name"], t) for p in pods if (t := _time(p.get("started_at"))) and t > at - timedelta(minutes=15)]
    started = "; started lately: " + ", ".join(f"{n} {_when(t, at)}" for n, t in young[:6]) if young else ""
    troubled = [p for p in pods if p.get("waiting") or p.get("restarts", 0) or not _ready(p.get("ready", ""))]
    if not troubled:  # a workload without any pod is not in this list: the metric "pods ready" shows it (C09)
        return f"the {len(pods)} pods that exist in opspilot-apps are ready, none restarted{finished}{started}"
    shown = []
    for p in troubled[:5]:
        why = p.get("waiting") or p.get("last_exit") or p.get("phase")
        shown.append(f"{p['name']} {p.get('ready')} ready, {p.get('restarts', 0)} restarts ({why})")
    return f"{len(troubled)} of {len(pods)} pods not well{finished}: " + "; ".join(shown) + started


def _time(raw: object) -> datetime | None:
    try:
        return parse_time(raw) if isinstance(raw, str) and raw else None
    except ToolError:
        return None


def _when(moment: datetime, at: datetime) -> str:
    """A moment in words, against the alarm the evidence describes."""
    minutes = (at - moment).total_seconds() / 60
    if minutes < 0:
        return f"{-minutes:.0f} min AFTER the alarm"
    return f"{minutes:.0f} min before the alarm" if minutes < 120 else f"{minutes / 60:.0f} h before the alarm"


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


def _rollout_line(service: str, answer: ToolAnswer, at: datetime, pods: list[dict[str, Any]]) -> str:
    """The newest rollout: when (against the alarm) and what it changed; and pods that started without one."""
    if not answer.ok:
        return "no answer"
    d = answer.data
    revisions = d.get("revisions", [])
    newest, older = (revisions[0] if revisions else {}), (revisions[1] if len(revisions) > 1 else {})
    if newest.get("changes"):
        changes = "changed " + "; ".join(newest["changes"])
    elif not older:
        changes = "the first revision, nothing changed since"
    else:  # not "first revision", as until 9.10: something did change
        changes = "the pod template changed, but not its image, resources, args or any setting listed here"
    made, before = _time(newest.get("created")), _time(older.get("created"))
    if made and before and made < before:
        changes = f"went BACK to an earlier revision, which UNDID the change before it: {changes}"
    moved = _time(d.get("rolled_out"))
    progress = [c for c in d.get("conditions", []) if c.startswith("Progressing: ")]  # Kubernetes' own word for it
    stuck = bool(progress) and "NewReplicaSetAvailable" not in progress[0]
    when = f", rolled out {_when(moved, at)}" if moved else ""
    if stuck:
        when += " and NOT finished: the new pods are not ready"
    text = f"{service}: revision {d.get('revision')}, {d.get('ready')}/{d.get('replicas')} ready{when}; {changes}"
    mine = [(p, t) for p in pods if (t := _time(p.get("started_at")))]
    since = max(moved + timedelta(minutes=1), at - timedelta(minutes=15)) if moved and not stuck else None
    late = [(p, t) for p, t in mine if since and t > since]
    if late:
        names = ", ".join(f"{p['name']} {_when(t, at)}" for p, t in late[:3])
        which = "every pod" if len(late) == len(mine) else f"{len(late)} of {len(mine)} pods"
        text += f". Started WITHOUT a rollout ({which}; an old pod was replaced, or one was added): {names}"
    return text
