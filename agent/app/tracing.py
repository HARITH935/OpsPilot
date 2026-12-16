"""Tracing to Langfuse Cloud (step 9.5, ADR 0024 decision 4): each incident is one trace that can be opened and read.

    trace "incident <id>"   its id derived from the incident id, so every alert of the incident lands in it
    └─ alert <event id>     (agent) one run of the graph: the alert in, where the incident ended up out
       ├─ triage, dependency_analysis, metrics_agent, ..., conclude   (span) one per graph node, its timeline line out
       │  ├─ kubernetes.get_pods                                      (tool) the arguments in, the answer out
       │  └─ llm hypotheses                                           (generation) prompt, answer, tokens, model

Without LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY, Tracer() does nothing and sends nothing. With them the SDK
(OpenTelemetry underneath) sends finished observations in the background, in batches: a slow or unreachable Langfuse
never holds an investigation up; what it can't deliver is logged and dropped. What goes there is lab data (the
synthetic shop's metrics and logs, and the prompts built from them), never a secret: the tools answer with GitHub
logins, never e-mail addresses, and with no credentials.

`python -m app.tracing <incident id>` prints the incident's observations as Langfuse stored them (CI's check).
"""

from __future__ import annotations

import base64
import functools
import json
import logging
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, TypeVar

from langfuse import Langfuse, propagate_attributes
from langgraph.errors import GraphBubbleUp

from app.tools import ToolAnswer, Tools, ToolSpec

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://cloud.langfuse.com"  # Langfuse Cloud, EU; https://us.cloud.langfuse.com for the US region
F = TypeVar("F", bound=Callable[..., Any])


class Observation(Protocol):
    def update(self, **fields: Any) -> Any: ...


class _Nothing:
    """The observation when nothing is traced: updates go nowhere."""

    def update(self, **fields: Any) -> None:
        pass


NOTHING = _Nothing()


def trace_id(incident_id: str) -> str:
    """The incident's trace id: 32 hex characters derived from the incident id (the same id, the same trace)."""
    return Langfuse.create_trace_id(seed=incident_id)


class Tracer:
    def __init__(self, client: Langfuse | None = None, base_url: str = DEFAULT_BASE_URL) -> None:
        self.client = client
        self.base_url = base_url

    @property
    def enabled(self) -> bool:
        return self.client is not None

    @contextmanager
    def observe(self, name: str, as_type: str = "span", **start: Any) -> Iterator[Observation]:
        """One observation around a block, a child of the current one (OpenTelemetry's context: LangGraph copies it
        into the threads that run the specialists in parallel)."""
        if self.client is None:
            yield NOTHING
            return
        with self.client.start_as_current_observation(name=name, as_type=as_type, **start) as observation:  # type: ignore[call-overload]
            yield observation

    @contextmanager
    def alert(self, incident_id: str, event_id: str, service: str, alert: Any) -> Iterator[Observation]:
        """The root of one alert's run, in the incident's trace."""
        if self.client is None:
            yield NOTHING
            return
        with (
            self.client.start_as_current_observation(
                trace_context={"trace_id": trace_id(incident_id)},
                name=f"alert {event_id[:8]}",
                as_type="agent",
                input=alert,
            ) as root,
            propagate_attributes(trace_name=f"incident {incident_id}", tags=["opspilot-agent", service]),
        ):
            yield root

    def node(self, name: str, fn: F) -> F:
        """A graph node with a span around it. functools.wraps keeps the node's signature visible to LangGraph,
        which passes `runtime` only to nodes that ask for it."""
        if self.client is None:
            return fn

        @functools.wraps(fn)
        def traced(*args: Any, **kwargs: Any) -> Any:
            with self.observe(name) as span:
                try:
                    update = fn(*args, **kwargs)
                except GraphBubbleUp:  # LangGraph's own control flow (an interrupt, Phase 10), not a failure
                    raise
                except Exception as e:
                    span.update(level="ERROR", status_message=f"{type(e).__name__}: {e}"[:500])
                    raise
                span.update(output=node_output(update))
                return update

        return traced  # type: ignore[return-value]

    def flush(self) -> None:
        if self.client is not None:
            self.client.flush()

    def shutdown(self) -> None:
        if self.client is not None:
            self.client.shutdown()


def node_output(update: Any) -> Any:
    """What a node did, for its span: its timeline line(s), else the state fields it changed."""
    if not isinstance(update, Mapping):
        return None
    timeline = update.get("timeline") or []
    lines = [getattr(entry, "summary", str(entry)) for entry in timeline]
    if lines:
        return lines[0] if len(lines) == 1 else lines
    return sorted(update)


class TracedTools:
    """The tool session with a `tool` observation per call (inside the node that made it)."""

    def __init__(self, inner: Tools, tracer: Tracer) -> None:
        self._inner = inner
        self._tracer = tracer

    def call(self, server: str, tool: str, args: Mapping[str, Any]) -> ToolAnswer:
        with self._tracer.observe(f"{server}.{tool}", "tool", input=dict(args)) as observation:
            answer = self._inner.call(server, tool, args)
            if answer.ok:
                observation.update(output=answer.text)
            else:
                observation.update(output=answer.text, level="WARNING", status_message=answer.text[:500])
            return answer

    def describe(self) -> list[ToolSpec]:
        return self._inner.describe()


def tracer_from_env(env: Mapping[str, str]) -> Tracer:
    """Langfuse if the pod has both keys, else a tracer that does nothing. LANGFUSE_BASE_URL: the region (default EU);
    LANGFUSE_TRACING_ENVIRONMENT and LANGFUSE_RELEASE are read by the SDK itself."""
    public = env.get("LANGFUSE_PUBLIC_KEY", "").strip()
    secret = env.get("LANGFUSE_SECRET_KEY", "").strip()
    base_url = (env.get("LANGFUSE_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")
    if not (public and secret):
        return Tracer(None, base_url)
    return Tracer(Langfuse(public_key=public, secret_key=secret, base_url=base_url), base_url)


# ── Reading a trace back (CI) ────────────────────────────────────────────────────────────────────────────────────────
def stored(incident_id: str, env: Mapping[str, str], since: datetime | None = None) -> list[dict[str, Any]]:
    """The incident's observations as Langfuse stored them (its public API: GET /api/public/v2/observations, every
    page). `since` bounds the search; the default is the last day."""
    base_url = (env.get("LANGFUSE_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")
    login = f"{env['LANGFUSE_PUBLIC_KEY'].strip()}:{env['LANGFUSE_SECRET_KEY'].strip()}"
    headers = {"Authorization": "Basic " + base64.b64encode(login.encode()).decode()}
    start = (since or datetime.now(UTC) - timedelta(days=1)).astimezone(UTC)
    params = {
        "traceId": trace_id(incident_id),
        "fields": "core,basic",
        "limit": "1000",
        "fromStartTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    found: list[dict[str, Any]] = []
    for _ in range(20):  # pages; an empty page may still carry a cursor
        url = f"{base_url}/api/public/v2/observations?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:  # noqa: S310 (our own setting)
            body = json.loads(response.read())
        found += body.get("data") or []
        cursor = (body.get("meta") or {}).get("cursor")
        if not cursor:
            break
        params["cursor"] = cursor
    return found


def main(argv: list[str]) -> int:
    """`python -m app.tracing <incident id>`: one JSON line with the trace id, its observations' count, their types,
    names and levels, and the trace's address in Langfuse (to open it logged in). Exit 1 when the API can't be read
    (the reason in the line)."""
    if len(argv) != 1:
        print("usage: python -m app.tracing <incident id>", file=sys.stderr)
        return 2
    incident_id = argv[0]
    line: dict[str, Any] = {"traceId": trace_id(incident_id)}
    try:
        observations = stored(incident_id, os.environ)
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as e:
        line["error"] = f"{type(e).__name__}: {e}"[:300]
        print(json.dumps(line))
        return 1
    types: dict[str, int] = {}
    for o in observations:
        types[str(o.get("type"))] = types.get(str(o.get("type")), 0) + 1
    line |= {
        "observations": len(observations),
        "types": types,
        "names": sorted({str(o.get("name")) for o in observations}),
        "levels": sorted({str(o.get("level")) for o in observations if o.get("level") not in (None, "DEFAULT")}),
    }
    project = next((o["projectId"] for o in observations if o.get("projectId")), None)
    if project:
        base_url = (os.environ.get("LANGFUSE_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")
        line["url"] = f"{base_url}/project/{project}/traces/{line['traceId']}"
    print(json.dumps(line))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
