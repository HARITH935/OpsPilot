"""Carrying out approved plans and judging whether the shop recovered (10.3 + 10.5, ADR 0032 decisions 7 and 8).

`Remediator` is a thread beside the Kafka consumer. Every 15 s it moves each approved incident one step: a plan
waiting before `execute` is carried out; an incident waiting at `verify_recovery` gets a `RecoveryCheck` sample, and
a verdict once there is one; one waiting at `verify_fix` (10.4) gets the sandbox's verdict once its tests are done.
It holds an incident's lock only for that one step, never for the minutes of a check, so alerts and admins' answers
are never kept waiting long (writing a fix, a minute or two of model calls, is the one longer step).

Healthy = the target's pods all ready (the executor reports them), every affected service within the SLO (B3: p95 <
300 ms, errors < 1 %; no traffic counts as within) over the last 2 minutes, and no consumer group of theirs more than
50 messages behind. Recovered = healthy for 3 minutes in a row. Not recovered = no such 3 minutes within 10 minutes of
the action.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.executor_client import Executor, ExecutorUnavailable
from app.health import HealthReader, HealthUnavailable, PrometheusHealth
from app.investigation import SLO_ERROR_SHARE, SLO_P95_S
from app.state import IncidentState
from mcp_servers.common import UrlHttp, json_of

if TYPE_CHECKING:
    from app.consumer import Handler

log = logging.getLogger("agent")

HOLD = timedelta(minutes=3)  # B5.2: "re-queries SLO metrics for 3 min"
DEADLINE = timedelta(minutes=10)  # from the action: not recovered by then → a human takes over
FIX_DEADLINE = timedelta(minutes=20)  # a fix's tests: the sandbox stops itself after 15 min; 5 more for the answer
TICK_S = 15.0  # the scrape interval: a sample more often would see the same numbers
LAG_OK = 50  # messages a consumer group may be behind: they clear well inside the saga's 30 s at the lab's rate
LAG = "sum by (consumergroup) (kafka_consumergroup_lag >= 0)"  # the investigation's query (app/investigation.py)
# The SLO numbers over 2 minutes, not the dashboard's 5 (ADR 0032 addendum): a rollback ends C05's errors, but a 5-min
# rate would still show them for 5 min, and with the rollout and the 3-min hold that's 10 min, the deadline. 2 min =
# 8 scrapes: enough that one slow request doesn't start the 3 minutes over.
WINDOW = "2m"

Lag = Callable[[], Mapping[str, float]]


@dataclass(frozen=True)
class Sample:
    healthy: bool
    summary: str  # what was healthy, or what wasn't


class RecoveryCheck:
    def __init__(self, executor: Executor | None, health: HealthReader | None, lag: Lag | None) -> None:
        self._executor = executor
        self._health = health
        self._lag = lag
        self._since: dict[str, datetime] = {}  # incident → healthy since (in memory: a restart starts the 3 min over)

    def sample(self, state: IncidentState) -> Sample:
        plan = state.plan
        if plan is None:
            return Sample(False, "no plan")
        services = sorted({*state.affected_services, plan.target})
        problems: list[str] = []
        facts: list[str] = []
        if self._executor is None:
            problems.append("no executor to ask about the pods")
        else:
            try:
                pods = self._executor.pods(plan.target)
                line = f"{plan.target} {pods.ready} of {pods.desired} pods ready"
                if pods.settled:
                    facts.append(line)
                else:  # crash-looping, or the new pods of a rollout not all up yet
                    problems.append(line + " (not all of the latest pods are up)")
            except ExecutorUnavailable as e:
                problems.append(f"{plan.target}'s pods unknown: {e}")
        if self._health is None:
            problems.append("no service health here (Prometheus)")
        else:
            try:
                rows = {r.name: r for r in self._health.read().services}
            except HealthUnavailable as e:
                rows = {}
                problems.append(str(e))
            for name in services:
                row = rows.get(name)
                if row is None:
                    continue  # no HTTP traffic at all (Redis, a consumer-only service): nothing to hold against it
                if row.p95_seconds is not None and row.p95_seconds >= SLO_P95_S:
                    problems.append(f"{name} p95 {row.p95_seconds:.2f} s (SLO < {SLO_P95_S})")
                if row.error_share is not None and row.error_share >= SLO_ERROR_SHARE:
                    problems.append(f"{name} errors {row.error_share:.1%} (SLO < {SLO_ERROR_SHARE:.0%})")
            if rows:
                facts.append(f"SLOs met by {', '.join(n for n in services if n in rows) or 'no service with traffic'}")
        if self._lag is not None:
            try:
                lags = self._lag()
            except Exception as e:  # Prometheus away or a body of the wrong shape: unknown is not healthy
                problems.append(f"consumer lag unknown ({type(e).__name__})")
                lags = {}
            behind = {n: lags[n] for n in services if lags.get(n, 0) > LAG_OK}
            problems += [f"{n} {v:.0f} messages behind (> {LAG_OK})" for n, v in sorted(behind.items())]
            if lags and not behind:
                facts.append(f"no consumer more than {LAG_OK} messages behind")
        if problems:
            return Sample(False, "; ".join(problems))
        return Sample(True, "; ".join(facts))

    def judge(self, state: IncidentState, now: datetime) -> dict[str, object] | None:
        """The verdict for `verify_recovery`, or None: keep waiting."""
        sample = self.sample(state)
        key = state.incident_id
        if sample.healthy:
            since = self._since.setdefault(key, now)
            if now - since >= HOLD:
                del self._since[key]
                return {"recovered": True, "summary": f"healthy for {_minutes(now - since)}: {sample.summary}"}
            return None
        self._since.pop(key, None)  # 3 minutes in a row: one bad sample starts them over
        if state.executed_at is not None and now - state.executed_at >= DEADLINE:
            return {"recovered": False, "summary": sample.summary}
        return None


def fix_verdict(executor: Executor | None, state: IncidentState, now: datetime) -> dict[str, object] | None:
    """The verdict for `verify_fix` (10.4), or None: the tests still run. The executor's answer once the sandbox is
    done (asking it, once passed, opens the pull request); no answer within FIX_DEADLINE of the start is a failure."""
    elapsed = now - state.executed_at if state.executed_at is not None else timedelta(0)
    late = elapsed >= FIX_DEADLINE
    if executor is None:
        return {"state": "failed", "summary": "no executor to ask"} if late else None
    try:
        run = executor.fix(state.fix_id)
    except ExecutorUnavailable as e:
        return {"state": "failed", "summary": f"no answer from the executor: {e}"} if late else None
    if run.state != "testing":
        return {"state": run.state, "summary": run.summary, "pull_request": run.pull_request}
    if late:
        return {"state": "failed", "summary": f"still testing {_minutes(elapsed)} after the start"}
    return None


class Remediator:
    """The thread. A bug ends it (logged once): liveness then fails and Kubernetes restarts the pod, which picks the
    approved incidents up again from the store (`seed`), as the consumer loop does with its offsets."""

    def __init__(
        self,
        handler: Handler,
        check: RecoveryCheck,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        tick: float = TICK_S,
    ) -> None:
        self._handler = handler
        self._check = check
        self._clock = clock
        self._tick = tick
        self._watched: set[str] = set()
        self._guard = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="remediate", daemon=True)

    def watch(self, incident_id: str) -> None:
        with self._guard:
            self._watched.add(incident_id)

    def watching(self) -> set[str]:
        with self._guard:
            return set(self._watched)

    def seed(self) -> None:
        """After a restart: the diagnosed incidents (resolved and escalated ones are finished) that wait at a step."""
        for incident_id in self._handler.waiting_remediations():
            self.watch(incident_id)

    def once(self) -> None:
        for incident_id in sorted(self.watching()):
            if self._handler.remediate(incident_id, self._check, self._clock()):
                with self._guard:
                    self._watched.discard(incident_id)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        try:
            self.seed()
            while not self._stop.is_set():
                self.once()
                self._stop.wait(self._tick)
        except Exception:
            log.exception("the remediation loop stopped on an unexpected error")


def health_from_env(env: Mapping[str, str]) -> HealthReader | None:
    """The SLO numbers over WINDOW, straight from Prometheus (no Jaeger: the check needs no links)."""
    if not env.get("PROMETHEUS_URL"):
        return None
    return PrometheusHealth(UrlHttp(env["PROMETHEUS_URL"], "Prometheus"), None, window=WINDOW)


def lag_from_env(env: Mapping[str, str]) -> Lag | None:
    """Each consumer group's lag from Prometheus (the group is named after its service), if the pod has its address."""
    if not env.get("PROMETHEUS_URL"):
        return None
    prometheus = UrlHttp(env["PROMETHEUS_URL"], "Prometheus")

    def read() -> dict[str, float]:
        body = json_of(prometheus.get("/api/v1/query", {"query": LAG}), "Prometheus")
        out: dict[str, float] = {}
        for item in body["data"]["result"]:
            value = float(item["value"][1])
            if math.isfinite(value):
                out[item["metric"].get("consumergroup", "")] = value
        return out

    return read


def _minutes(span: timedelta) -> str:
    seconds = int(span.total_seconds())
    return f"{seconds // 60} min {seconds % 60} s" if seconds % 60 else f"{seconds // 60} min"
