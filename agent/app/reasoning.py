"""The investigation's second half (Part B §B5.2, step 9.4, ADR 0024 decision 1): the LLM reasons over the evidence
that code gathered, and code checks every claim it makes.

    gather → hypotheses → verifier ─┬─ (first review of the look, or best < 0.7) → probe → verifier
                                    └─ (checked once and confident, or 3 probes, or near 25 steps) → conclude → END

- **hypotheses:** the model reads every piece of evidence (summary, exact query, the tool's answer) and forms 1-3
  root-cause hypotheses: which service, which category, how sure, and the ids of the evidence for and against.
- **verifier** (B5.2's reflection): a second call, as a sceptical reviewer. Is each claim backed by what it cites?
  Does other evidence contradict it? What is the strongest other explanation, and does the evidence rule it out? A
  verdict (supported / unsure / refuted), a new confidence, and the one check that would tell the two apart.
- **probe:** the model picks ONE tool call (function calling) from the read-only tools the MCP servers declare; code
  runs it, the answer becomes evidence, and the verifier looks again. Every look probes once before it concludes
  (9.7: in the first graded run the reviewer agreed 22 times out of 22, so no probe ever ran), then again while no
  hypothesis reaches 0.7. At most 3 per look.
- **conclude:** a root cause only if the verifier called it "supported" with confidence ≥ 0.7 (status diagnosed);
  otherwise escalated, with the reason and the best guess, for a human.

An incident can have up to 3 looks (app/investigation.py, 9.7): a later look is told what the earlier ones concluded,
and sees their evidence as one-line summaries and its own in full. Each look has its own 25 steps and 3 probes, and
(9.8, ADR 0030) its own token budget; a look that began with an alarm after "transient" is told so.

What code enforces, not the model: an answer's shape is a JSON schema in which root_service can only be a service
the evidence names, category one of the chaos scenarios' categories, and a cited id one of the evidence ids
(constrained output; the ids only up to MAX_LISTED_IDS). Then, again in code: ids that don't exist are removed, a
hypothesis left without support is rejected, "unsure" can't count as confident. Since 9.9 (ADR 0035): while an alarmed
signal is still out of normal and not recovering (app/signals.py), "transient" is not among the categories offered at
all; nor (ADR 0043) while a dependency that ran before the trouble is scaled to 0. If the model can't be asked (kill
switch, budget, an error), the incident is escalated and the reason is on its timeline: the agent never guesses without
the model.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from langgraph.runtime import Runtime

from app.facts import stopped
from app.investigation import Context, anchor, evidence_of
from app.llm import Function, Guarded, LlmRequest, LlmUnavailable
from app.state import Evidence, Hypothesis, IncidentState, TimelineEntry
from app.tools import Tools
from mcp_servers.common import clip, iso

CONFIDENT = 0.7  # B5.2: below this the verifier loop probes
MAX_PROBES = 3  # B5.2: "loops < 3", per look
MAX_STEPS = 25  # B5.2 / CLAUDE.md §9: graph steps per look (per incident until 9.7; at most 3 looks, ADR 0028)
MAX_HYPOTHESES = 3
MAX_LISTED_IDS = 100  # above this the schema stops listing the evidence ids: Gemini refused one with 160 (400)

# The categories of the chaos scenarios' ground truth (chaos/scenarios/C01-C12, B6), what 9.6 grades against. The
# meanings are general SRE ones, not the scenarios' injections. 9.7 (ADR 0028): each says WHAT is wrong (a value,
# new code, code already there, a dependency), as Part B's catalogue does, so they don't overlap: in the first graded
# run "a newly deployed version misbehaves" also took in a wrong setting a rollout brought.
CATEGORIES = {
    "config_error": "a setting has a wrong value (an environment variable, a URL, a file path, a key or secret): the "
    "code is fine, the value isn't, whether a rollout brought it or not",
    "code_bug": "a defect in code that was already running (e.g. a memory leak: memory that keeps growing at steady "
    "traffic until the process is killed; an exception on some path): the previous version would do it too",
    "faulty_release": "a new version of the code (a new image or build) misbehaves: errors or slowness begin with its "
    "rollout, and no wrong setting explains them",
    "missing_index": "the database lacks an index a query needs: slow queries, latency growing with data",
    "misconfigured_pool": "a pool (database connections, threads) is set too small: requests wait for a connection",
    "slow_consumer": "a message consumer falls behind: Kafka lag grows",
    "resource_saturation": "CPU or memory is exhausted by the load: throttling, slowness, out-of-memory kills that "
    "come with more traffic and that more replicas would relieve",
    "network_latency": "the network between components is slow: latency without errors in the services' own work",
    "dependency_down": "a dependency the shop runs (a database, a cache, the message broker) is unreachable or gone",
    "external_dependency": "an outside provider the shop calls (e.g. the payment provider) fails or is slow: the "
    "failures come from it, not from the shop's own work",
    "transient": "a short disruption that healed by itself (e.g. a pod killed and replaced) and does not continue",
}
SOURCE_OF = {"prometheus": "metrics", "loki": "logs", "jaeger": "traces", "kubernetes": "k8s", "github": "changes"}
# Kubernetes and GitHub answer for the moment they're asked, not the alert's. The prompt says "now" for them, not the
# clock's reading: the same evidence then makes the same prompt, which a replayed cassette needs (9.5)
NOW_SOURCES = ("k8s", "changes")

SYSTEM = """You are the diagnosis step of OpsPilot, which investigates incidents in a small e-commerce shop on \
Kubernetes: an api-gateway in front of order-service, inventory-service and payment-service, which run an order saga \
over Kafka and keep their data in PostgreSQL; inventory-service caches products in Redis. An anomaly detector raised \
the alert. Code has already asked Prometheus, Loki, Jaeger, Kubernetes and GitHub fixed questions; each answer is a \
piece of evidence with an id in square brackets.

Rules:
- Base every claim on the evidence and cite the ids exactly as given. Never invent an id, a number or an event.
- Errors travel upstream: a caller (like api-gateway) often only passes on the failure of a service it calls. Prefer \
the deepest service that is itself failing.
- A Kubernetes change (a new revision, a changed environment variable, a new image) shortly before the trouble is \
strong evidence; so are crash logs, failing traces and pods that are not ready.
- Healthy-looking evidence counts too: it can contradict a hypothesis. The alert says that something was unusual, \
not why.
- Check whether the trouble is still going on. If the metrics show the services healthy at the alert's moment (no 5xx, \
normal latency, pods ready, no restarts in the window), a hypothesis about an ongoing fault must explain that; a \
disruption that healed by itself (e.g. pods replaced) is "transient".
- Metrics are given now and before: "before" is the median of 10 minutes that ended 5 minutes before the first alarm. \
"What changed most" ranks the changes. The cause is often a change in one service only; effects show in several. A \
value that is the same as before is normal for this shop, however high it looks.
- Each rollout is given with its time against the alarm. One long before a sudden trouble hardly caused it; a pod that \
started without a rollout replaced one that was killed or evicted, or was added by scaling.
- Evidence named "alarm signal" compares each signal the detector alarmed on with its normal range before the \
trouble: back to normal, recovering, or still out of normal at the alarm's end. Still out of normal \
means the trouble is going on. A signal that keeps rising while the traffic stays about the same points at something \
that accumulates (memory that is never freed, a growing backlog), not at more load.
- Warnings while a process starts (connections retried during boot, probes failing until it is ready) are normal \
unless they continue.
- Logs and traces come in two windows: the last 5 minutes up to the alert's moment, and the 15 minutes before them. \
An error that was already there before, at a similar rate, is the shop's background noise and not the cause: the \
cause starts or grows with the trouble.
- Name the category by what is wrong: a value (config_error), a new version's code (faulty_release), code that was \
already running (code_bug), or a dependency. When two fit, choose the more specific one (a pool set too small is \
misconfigured_pool, not config_error).
- An incident is looked at again when its alarms continue or spread. An earlier look's conclusion is a hypothesis \
like any other: weigh it against the newer evidence; alarms that continue contradict "transient".
- Confidence is your honest probability that the hypothesis is the root cause. Use 0.9 only when the evidence leaves \
little doubt, and stay low when the evidence is thin or only the alert itself points somewhere."""


MEMORY_NOTE = (
    'Evidence with the source "memory" is background, not an observation of this incident: sections of the runbooks '
    "about failures that look similar, and earlier incidents with how they ended. It tells you what to check, and what "
    "helped before. It never shows that the same thing is happening now: a claim needs this incident's own evidence "
    "(logs, metrics, traces, Kubernetes, changes). Cite memory only next to such evidence, and ignore it when it does "
    "not fit."
)


# ── Nodes ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def hypotheses(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    services, ids, allowed = known_services(state), [e.data_ref for e in state.evidence], categories_for(state)
    prompt = (
        f"{_header(state)}\n\nCategories:\n{_categories(state)}\n\n{_evidence(state)}\n\n"
        f"Form 1 to {MAX_HYPOTHESES} root-cause hypotheses, the most likely first."
    )
    request = LlmRequest("hypotheses", SYSTEM, prompt, schema=_hypotheses_schema(services, ids, list(allowed)))
    try:
        answer = _llm(runtime).ask(request, look_tokens(state))
    except LlmUnavailable as e:
        return _step(runtime, "hypotheses", f"no hypotheses: {e}", hypotheses=[])
    found, notes = [], []
    for n, raw in enumerate(_objects(answer.data, "hypotheses")[:MAX_HYPOTHESES], start=1):
        h, note = _grounded(f"h{n}", raw, raw, services, set(ids), allowed)
        if note:
            notes.append(note)
        if h is not None:
            found.append(h)
    found.sort(key=lambda h: -h.confidence)
    line = "; ".join(_line(h) for h in found) or "none survived the checks"
    return _step(
        runtime,
        "hypotheses",
        f"{len(found)} hypotheses: {line}" + (f" (dropped: {'; '.join(notes)})" if notes else "") + _spent(answer),
        hypotheses=found,
        token_usage=state.token_usage + answer.tokens,
    )


def verifier(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    services, ids = known_services(state), [e.data_ref for e in state.evidence]
    listed = "\n".join(
        f"{h.id}: {h.statement} (service {h.root_service}, category {h.category}, confidence {h.confidence:.2f}; "
        f"supporting {', '.join(h.supporting) or 'none'}; contradicting {', '.join(h.contradicting) or 'none'})"
        for h in state.hypotheses
    )
    prompt = (
        f"{_header(state)}\n\nHypotheses to check:\n{listed}\n\n{_evidence(state)}\n\n"
        "You did not write these hypotheses: check each as a sceptical reviewer, since one who agrees by default is "
        "useless. Is every claim backed by the evidence it cites? Does other evidence contradict it? A hypothesis "
        "with contradicting evidence it doesn't explain is at most unsure. Then name the strongest alternative: "
        "another service or category that would explain the same evidence. A hypothesis is supported only if the "
        "evidence rules that alternative out; if it doesn't, it is unsure. For each: a verdict (supported, unsure or "
        "refuted), a new confidence, the ids that support and that contradict it, the reason in one sentence, the "
        "alternative, and the one check (a query) that would best tell the hypothesis and the alternative apart."
    )
    schema = _reviews_schema([h.id for h in state.hypotheses], ids)
    try:
        answer = _llm(runtime).ask(LlmRequest("verify", SYSTEM, prompt, schema=schema), look_tokens(state))
    except LlmUnavailable as e:  # unverified: nothing may count as confident
        capped = [h.model_copy(update={"confidence": min(h.confidence, CONFIDENT - 0.01)}) for h in state.hypotheses]
        return _step(runtime, "verifier", f"not verified: {e}", hypotheses=capped, next_check="", alternative="")
    reviews = {r.get("id"): r for r in _objects(answer.data, "reviews")}
    kept, notes = [], []
    for h in state.hypotheses:
        review = reviews.get(h.id)
        if review is None:  # not reviewed: kept, but not as confident
            kept.append(h.model_copy(update={"confidence": min(h.confidence, CONFIDENT - 0.01)}))
            continue
        if review.get("verdict") == "refuted":
            notes.append(f"{h.id} refuted: {clip(str(review.get('reason', '')), 160)}")
            continue
        checked, note = _grounded(h.id, h.model_dump(), review, services, set(ids), categories_for(state))
        if checked is None:
            notes.append(note)
            continue
        if review.get("verdict") != "supported":  # "unsure" is never confident, whatever number came with it
            checked = checked.model_copy(update={"confidence": min(checked.confidence, CONFIDENT - 0.01)})
        kept.append(checked)
    kept.sort(key=lambda h: -h.confidence)
    best = reviews.get(kept[0].id, {}) if kept else {}
    line = "; ".join(_line(h) for h in kept) or "none left"
    summary = f"{line}" + (f" (out: {'; '.join(notes)})" if notes else "")
    if best.get("reason"):
        summary += f"; why: {clip(str(best['reason']), 200)}"
    alternative = clip(str(best.get("alternative", "")), 300)
    if alternative:
        summary += f"; alternative: {clip(alternative, 200)}"
    return _step(
        runtime,
        "verifier",
        summary + _spent(answer),
        hypotheses=kept,
        next_check=clip(str(best.get("next_check", "")), 300),
        alternative=alternative,
        token_usage=state.token_usage + answer.tokens,
    )


def probe(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    tools, n = _tools(runtime), state.probes + 1
    functions = tuple(
        Function(f"{spec.server}__{spec.name}", clip(spec.description, 600), spec.parameters)
        for spec in tools.describe()
    )
    asked = "\n".join(f"- {_asked(e)}" for e in state.evidence if not e.data_ref.startswith("alert:"))
    leading = "\n".join(f"{h.id}: {_line(h)}: {h.statement}" for h in state.hypotheses)
    prompt = (
        f"{_header(state)}\n\nHypotheses, the most likely first:\n{leading}\n\n"
        f"The reviewer's strongest alternative: {state.alternative or '(none given)'}\n"
        f"The reviewer's open question: {state.next_check or '(none given)'}\n\n"
        f"The alert's window ended at {iso(anchor(state))}: pass it as `at` or `end` where a tool takes one, so the "
        f"answer describes the alarm.\n\nAlready asked (don't repeat these):\n{asked}\n\n"
        f"Evidence so far:\n{_render(state.evidence, details=False)}\n\n"
        "Call exactly one tool: the one whose answer would best tell the leading hypothesis from the alternative."
    )
    if not functions:
        return _step(runtime, "probe", f"probe {n}: no tools to call", probes=n, next_check="")
    try:
        answer = _llm(runtime).ask(LlmRequest("probe", SYSTEM, prompt, functions=functions), look_tokens(state))
    except LlmUnavailable as e:
        return _step(runtime, "probe", f"probe {n}: none: {e}", probes=n, next_check="")
    server, _, tool = str(answer.data.get("name", "")).partition("__")
    source = SOURCE_OF.get(server)
    if source is None:
        return _step(runtime, "probe", f"probe {n}: an unknown tool {answer.data.get('name')!r}", probes=n)
    args = answer.data.get("args")
    result = tools.call(server, tool, args if isinstance(args, dict) else {})
    now = runtime.context.clock() if source in NOW_SOURCES else None  # they answer for "now"
    item = evidence_of(source, result, anchor(state), clip(result.text, 240), now)  # type: ignore[arg-type]
    item = item.model_copy(update={"summary": f"probe {n}: {item.summary}"})
    return _step(
        runtime,
        "probe",
        f"{item.summary} [{item.data_ref}] ← {result.query}" + _spent(answer),
        evidence=[item],
        probes=n,
        token_usage=state.token_usage + answer.tokens,
    )


def conclude(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """The look's conclusion. A later look's replaces an earlier one's: the incident stands where its newest look
    left it. Each is kept in `concluded` (without the clock's time) to tell a later look."""
    best = state.hypotheses[0] if state.hypotheses else None
    if best is not None and best.confidence >= CONFIDENT:
        cites = ", ".join(best.supporting)
        root = f"{best.root_service}, {best.category} ({best.confidence:.2f})"
        summary = f"root cause: {root}: {best.statement} [{cites}]"
        return _step(runtime, "conclude", summary, root_cause=best, status="diagnosed", concluded=_told(state, summary))
    if best is None:
        why = "no hypothesis the evidence supports"
    elif state.probes >= MAX_PROBES:
        why = f"still below {CONFIDENT} after {state.probes} probes"
    elif look_steps(state) + 1 >= MAX_STEPS:
        why = f"the look's {MAX_STEPS}-step limit"
    else:
        why = f"below {CONFIDENT} and nothing left to check"
    guess = f"; best guess: {_line(best)}: {best.statement}" if best else ""
    summary = f"escalated to a human: {why}{guess}"
    return _step(runtime, "conclude", summary, root_cause=None, status="escalated", concluded=_told(state, summary))


# ── Routes ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def look_steps(state: IncidentState) -> int:
    """The steps of the latest look so far (9.7: the 25-step limit counts per look)."""
    return state.step_count - state.look_step


def look_tokens(state: IncidentState) -> int:
    """The tokens of the latest look so far (9.8, ADR 0030: the token budget counts per look, like the steps; in the
    second graded run the incident-wide budget refused C05's and C06's last review after both had the right answer)."""
    return state.token_usage - state.look_tokens


def after_gather(state: IncidentState, runtime: Runtime[Context]) -> str:
    """To the model if the pod has one; the look needs at least hypotheses + verifier + conclude."""
    if runtime.context.llm is None:
        return "end"
    return "hypotheses" if look_steps(state) + 3 <= MAX_STEPS else "conclude"


def after_hypotheses(state: IncidentState) -> str:
    return "verifier" if state.hypotheses and look_steps(state) + 2 <= MAX_STEPS else "conclude"


def after_verifier(state: IncidentState) -> str:
    """Every look checks once before it concludes (9.7), also after a review that failed (it gets a second chance);
    then it probes again only while the best is below CONFIDENT and the reviewer has a question. At most MAX_PROBES,
    and always room left for probe + verifier + conclude."""
    if not state.hypotheses:
        return "conclude"
    room = look_steps(state) + 3 <= MAX_STEPS
    if state.probes == 0:
        return "probe" if room else "conclude"
    best = state.hypotheses[0].confidence
    if best >= CONFIDENT or not state.next_check or state.probes >= MAX_PROBES:
        return "conclude"
    return "probe" if room else "conclude"


# ── Helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def known_services(state: IncidentState) -> list[str]:
    """Every service the incident's evidence names: what root_service may be. Also one that is gone: in the sixth
    graded run Redis (C09) had no pod left, so the agent wrote "Redis is down" and could not name it."""
    names = set(state.affected_services) | set(state.blast_radius) | set(state.root_candidates)
    for alert in state.alerts:
        names |= {signal.column.split(".", 1)[0] for signal in alert.payload.top_signals}
    for item in state.evidence:
        data = _json(item.detail)
        if item.query.startswith("jaeger.service_dependencies("):
            names |= {name for edge in data.get("edges", []) for name in (edge.get("caller"), edge.get("callee"))}
        if item.query.startswith("kubernetes.get_pods("):
            names |= {pod.get("app") for pod in data.get("pods", [])}
        if (
            "kube_statefulset_replicas" in item.query
        ):  # "pods wanted": a workload scaled to 0 has no pod, but this names it
            labels = [series.get("labels", {}) for series in data.get("series", [])]
            names |= {found.get("deployment") or found.get("statefulset") for found in labels}
    return sorted(name for name in names if isinstance(name, str) and name)


def categories_for(state: IncidentState) -> dict[str, str]:
    """The categories the model may choose: all, except "transient" while an alarmed signal is still out of normal
    and not recovering (9.9, ADR 0035) or a dependency is switched off (ADR 0043): a fault that goes on has not healed
    by itself."""
    if not state.ongoing and not stopped(state):
        return CATEGORIES
    return {name: meaning for name, meaning in CATEGORIES.items() if name != "transient"}


def _grounded(
    hid: str,
    base: dict[str, Any],
    answer: dict[str, Any],
    services: list[str],
    ids: set[str],
    categories: Mapping[str, str] = CATEGORIES,
) -> tuple[Hypothesis | None, str]:
    """A hypothesis from the model's answer, if it stands: cited ids that exist, a known service and an offered
    category, at least one piece of supporting evidence. Otherwise None and why."""
    supporting = [i for i in _list(answer.get("supporting")) if i in ids]
    contradicting = [i for i in _list(answer.get("contradicting")) if i in ids]
    service, category = base.get("root_service"), base.get("category")
    if service not in services:
        return None, f"{hid}: unknown service {service!r}"
    if category not in categories:
        why = "not offered: the trouble is still going on" if category in CATEGORIES else "unknown"
        return None, f"{hid}: category {category!r} {why}"
    if not supporting:
        return None, f"{hid}: cites no evidence that exists"
    if all(i.startswith("memory:") for i in supporting):  # 11.2: background can't carry a claim by itself
        return None, f"{hid}: rests on memory alone (runbooks and earlier incidents are not observations of this one)"
    try:
        confidence = min(max(float(answer.get("confidence", 0)), 0.0), 1.0)
    except (TypeError, ValueError):
        confidence = 0.0
    h = Hypothesis(
        id=hid,
        statement=clip(str(base.get("statement", "")), 600),
        root_service=service,
        category=category,
        confidence=confidence,
        supporting=list(dict.fromkeys(supporting)),
        contradicting=list(dict.fromkeys(contradicting)),
    )
    return h, ""


def _cite_schema(ids: list[str]) -> dict[str, Any]:
    """A list of evidence ids. While they are few the schema allows only those. A third look's 160 made a schema Gemini
    refuses ("too many states"), and the look ended without an answer; then any text passes and _grounded(), which
    drops ids that don't exist in both cases, is the check."""
    item: dict[str, Any] = {"type": "string"}
    if len(ids) <= MAX_LISTED_IDS:
        item["enum"] = ids
    return {"type": "array", "items": item}


def _hypotheses_schema(services: list[str], ids: list[str], categories: list[str]) -> dict[str, Any]:
    cite = _cite_schema(ids)
    hypothesis = {
        "type": "object",
        "properties": {
            "statement": {"type": "string", "description": "the root cause in one or two sentences"},
            "root_service": {"type": "string", "enum": services},
            "category": {"type": "string", "enum": categories},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "supporting": cite,
            "contradicting": cite,
        },
        "required": ["statement", "root_service", "category", "confidence", "supporting", "contradicting"],
    }
    return {
        "type": "object",
        "properties": {"hypotheses": {"type": "array", "minItems": 1, "maxItems": MAX_HYPOTHESES, "items": hypothesis}},
        "required": ["hypotheses"],
    }


def _reviews_schema(hids: list[str], ids: list[str]) -> dict[str, Any]:
    cite = _cite_schema(ids)
    review = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "enum": hids},
            "verdict": {"type": "string", "enum": ["supported", "unsure", "refuted"]},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "supporting": cite,
            "contradicting": cite,
            "reason": {"type": "string"},
            "alternative": {
                "type": "string",
                "description": "the strongest other explanation of the same evidence: service, category and why",
            },
            "next_check": {
                "type": "string",
                "description": "the one query that would best tell the hypothesis and the alternative apart",
            },
        },
        "required": [
            *("id", "verdict", "confidence", "supporting", "contradicting"),
            *("reason", "alternative", "next_check"),
        ],
    }
    return {
        "type": "object",
        "properties": {"reviews": {"type": "array", "items": review}},
        "required": ["reviews"],
    }


def _header(state: IncidentState) -> str:
    alerts = "\n".join(
        f"- {a.payload.service}: score {a.payload.score:.3g} > threshold {a.payload.threshold:.3g}, window "
        f"{iso(a.payload.window_start)} to {iso(a.payload.window_end)}; top signals: "
        + ", ".join(f"{s.column} {s.ratio:.3g}x its normal error" for s in a.payload.top_signals)
        for a in state.alerts
    )
    earlier = ""
    if state.concluded:
        earlier = "\nEarlier looks at this incident (since then its alarms continued or spread):\n" + "\n".join(
            f"- {line}" for line in state.concluded
        )
    if state.look_cause == "after_transient":  # 9.8: told plainly why this look began
        earlier += (
            f'\nThis look began because the detector alarmed again after look {state.looks - 1} concluded "transient" '
            "(healed by itself, not continuing). Check whether the trouble is still going on at this look's moment: if "
            'it is, "transient" was wrong and the cause is still to be found. If the services are healthy again, '
            '"transient" may still be right: an alarm says something was unusual, not why.'
        )
    return (
        f"Incident {state.incident_id} ({state.severity or 'no severity'}).\nAlerts:\n{alerts}\n"
        f"Root candidates from the dependency graph (the deepest failing services): "
        f"{', '.join(state.root_candidates) or 'none'}.\nBlast radius: {', '.join(state.blast_radius) or 'none'}."
        f"{earlier}"
    )


def _evidence(state: IncidentState) -> str:
    """This look's evidence with the tools' answers; an earlier look's as one-line summaries (still citable): they
    described an earlier moment, and in full they would crowd out the new (and the look's token budget)."""
    older, newer = state.evidence[: state.look_evidence], state.evidence[state.look_evidence :]
    text = f"Evidence:\n{_render(newer, details=True)}"
    if older:
        text = f"Evidence from earlier looks (summaries):\n{_render(older, details=False)}\n\n{text}"
    if any(e.source == "memory" for e in state.evidence):  # only then: a prompt without memory stays what it was (9.5)
        text = f"{MEMORY_NOTE}\n\n{text}"
    return text


def _told(state: IncidentState, summary: str) -> list[str]:
    """`concluded` with this look's conclusion added; the moment it looked at, not the clock's time (a replay)."""
    at = iso(state.look_at) if state.look_at else "?"
    return [*state.concluded, clip(f"look {state.looks}, at {at}: {summary}", 600)]


def _categories(state: IncidentState) -> str:
    listed = "\n".join(f"- {name}: {meaning}" for name, meaning in categories_for(state).items())
    if state.ongoing:  # 9.9: said plainly, with the signals, so the model knows why one is missing
        listed += (
            '\n(Not offered: "transient". These alarm signals are still out of normal at the alarm\'s end and not '
            f"recovering, so the trouble is going on: {', '.join(state.ongoing)}.)"
        )
    if down := stopped(state):
        listed += f'\n(Not offered: "transient". Scaled to 0 now, and running before the trouble: {", ".join(down)}.)'
    return listed


def _render(evidence: list[Evidence], details: bool) -> str:
    parts = []
    for e in evidence:
        when = "now (after the alert)" if e.source in NOW_SOURCES else iso(e.timestamp)
        text = f"[{e.data_ref}] {e.source}, {when}: {e.summary}"
        if _told_in_full(e):
            parts.append(text)
            continue
        text += f"\n  query: {e.query}"
        if details and e.detail:
            text += f"\n  answer: {e.detail}"
        parts.append(text)
    return "\n".join(parts)


def _told_in_full(e: Evidence) -> bool:
    """A comparison (app/comparison.py, app/signals.py) whose summary states its numbers: the prompt leaves out its
    query, up to 2000 characters of PromQL, and the raw answer. With 23 of them the prompt would be twice as long and
    a look's token budget gone after a few questions (9.10). Both stay in the incident for people."""
    return e.source == "metrics" and "quantile_over_time(" in e.query and not e.summary.startswith("probe ")


def _asked(e: Evidence) -> str:
    return f"{e.summary.partition(':')[0]} (now and before)" if _told_in_full(e) else e.query


def _line(h: Hypothesis) -> str:
    return f"{h.id} {h.root_service} {h.category} {h.confidence:.2f}"


def _spent(answer: Any) -> str:
    return " (from the cache)" if answer.cached else f" ({answer.tokens} tokens)"


def _objects(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """data[key] as a list of objects, whatever came back: an odd answer must not crash the consumer loop (and it would
    come back from the cache on every retry)."""
    return [item for item in _list(data.get(key)) if isinstance(item, dict)]


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _json(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _step(runtime: Runtime[Context], step: str, summary: str, **update: Any) -> dict[str, Any]:
    entry = TimelineEntry(at=runtime.context.clock(), step=step, summary=clip(summary, 1000))
    return {**update, "step_count": 1, "timeline": [entry]}


def _llm(runtime: Runtime[Context]) -> Guarded:
    llm = runtime.context.llm
    if llm is None:  # after_gather checks this first: here it would be a bug
        raise RuntimeError("a reasoning node ran without an LLM")
    return llm


def _tools(runtime: Runtime[Context]) -> Tools:
    tools = runtime.context.tools
    if tools is None:
        raise RuntimeError("the probe ran without tools")
    return tools
