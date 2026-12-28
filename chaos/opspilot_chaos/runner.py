"""Runs one scenario (ADR 0018 §6): check → quiet → inject → signal seen → keep it on → ALWAYS revert → recovered.

The order matters:
1. The fence (safety.check): a scenario outside opspilot-apps is refused before anything is touched.
2. Quiet first: the signal must be at or below its line BEFORE the fault, or seeing it later proves nothing.
3. Inject, remembering how to undo each step.
4. Wait until the signal crosses its line (the fault is visible, in the same numbers a Grafana panel shows),
   then leave the fault on for `duration` seconds. With a stand-in for the admin (Phase 10's acceptance), longer:
   until the agent's verdict on the plan the stand-in approved, at most `watch_at_most` seconds.
5. Revert, in reverse order, in a `finally`: also when a step failed, the signal never came, or someone pressed
   Ctrl+C. A chaos tool that can leave the shop broken is worse than none.
6. Recovered: every Deployment / StatefulSet rolled out and ready, and an order through the front door CONFIRMED.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from pydantic import BaseModel

from opspilot_chaos import safety
from opspilot_chaos.cluster import Cluster
from opspilot_chaos.grafana import Annotations, NoAnnotations
from opspilot_chaos.prom import Prometheus
from opspilot_chaos.remediation import Remediation
from opspilot_chaos.scenario import Action, Scenario
from opspilot_chaos.traffic import Traffic

POLL = 5  # seconds between two looks at the signal or the rollout
SAMPLE = 30  # seconds between two logged signal values, while waiting and while the fault is on


class Watcher(Protocol):
    """Asked every SAMPLE s while the fault is in, so it stays in longer than its `duration`: Phase 10's stand-in for
    the admin (opspilot_chaos/remediation.py), and the live lab's "has somebody repaired it?" (live.py, 12.7)."""

    record: Remediation | None  # what the stand-in answered; None: nobody answers plans here

    def check(self) -> bool:
        """True once the fault may go: the agent's verdict is in, or somebody repaired it."""
        ...


class Result(BaseModel):
    """What happened, for the log, the CI summary and later the evals (Phase 13)."""

    id: str
    root_service: str  # the ground truth's root cause, so a result can be graded on its own (8.5, ADR 0023)
    category: str = ""  # the ground truth's category: the agent is graded on both (9.6, ADR 0027)
    passed: bool = False
    started_at: str
    warmup_seconds: float = 0  # shopping before the quiet check: the scenario's own, or the run's longer one
    held_seconds: float = 0  # how long the fault stayed in once it showed: its duration, or the run's longer one
    injected_at: str | None = None
    signal_before: float | None = None
    pods_before: dict[str, int] = {}  # replicas of the touched Deployments when the fault starts (HPA)
    signal_value: float | None = None
    seconds_to_signal: float | None = None
    signal_during: list[float | None] = []  # every SAMPLE s while the fault stays on: does it hold, or was it a spike?
    reverted_at: str | None = None
    seconds_to_recover: float | None = None
    order_after: str | None = None
    errors: list[str] = []
    # Phase 10's acceptance (--remediate): the agent's plan, the stand-in's answer and the agent's verdict. Not part
    # of `passed`: whether the agent fixed the fault is a result to report, not the lab's own failure
    remediation: Remediation | None = None

    @classmethod
    def begin(cls, scenario: Scenario) -> Result:
        """An empty result. The runner fills it in as the run goes, so whoever holds it can follow the run live."""
        truth = scenario.ground_truth
        return cls(id=scenario.id, root_service=truth.root_service, category=truth.category, started_at=_utc())


def _deployments(scenario: Scenario) -> list[str]:
    """The Deployments a scenario changes: set_env and scale targets, and Chaos Mesh's app.kubernetes.io/name."""
    names: list[str] = []
    for action in scenario.inject:
        if action.set_env is not None:
            names.append(action.set_env.deployment)
        elif action.scale is not None and action.scale.kind == "Deployment":
            names.append(action.scale.name)
        elif action.chaos_mesh is not None:
            selector = action.chaos_mesh.spec.get("selector") or {}
            name = (selector.get("labelSelectors") or {}).get("app.kubernetes.io/name")
            if isinstance(name, str):
                names.append(name)
    return list(dict.fromkeys(names))  # each once, in order


def _utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _shown(value: float | None) -> str:
    return "no data" if value is None else f"{value:g}"


class Runner:
    def __init__(
        self,
        cluster: Cluster,
        prometheus: Prometheus,
        traffic: Traffic,
        order_once: Callable[[], str] | None,  # None: recovered = everything rolled out and ready, no order placed
        *,
        quiet_wait: float = 180,  # seconds the signal may take to settle before the fault
        recover_timeout: float = 300,  # seconds for rollouts + an order after the revert
        cooldown: float = 60,  # seconds of rest before the next scenario
        # Shopping before every fault, at least: the anomaly detector needs 10 min of complete data to score, so a
        # graded run (8.5, ADR 0023) uses 720 s; 0 = only each scenario's own warm-up, as in ordinary runs
        warmup_at_least: float = 0,
        # And held at least this long once it shows: the SLO rules wait 5 min ("for") before they fire, so a graded
        # run holds each fault 420 s to give them a fair chance (ADR 0023); 0 = each scenario's own duration
        hold_at_least: float = 0,
        annotations: Annotations | None = None,  # marks each fault on the Grafana dashboards (none: not marked)
        # Phase 10's acceptance: a stand-in for the admin for each fault (none: no plan is answered), and how long the
        # fault may stay in waiting for the agent's verdict
        stand_in: Callable[[Scenario, datetime], Watcher] | None = None,
        watch_at_most: float = 1800,
        log: Callable[[str], None] = print,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cluster, self.prometheus, self.traffic, self.order_once = cluster, prometheus, traffic, order_once
        self.quiet_wait, self.recover_timeout, self.cooldown = quiet_wait, recover_timeout, cooldown
        self.warmup_at_least, self.hold_at_least = warmup_at_least, hold_at_least
        self.annotations = annotations or NoAnnotations()
        self.stand_in, self.watch_at_most = stand_in, watch_at_most
        self.log, self.sleep, self.now = log, sleep, now

    # ── the steps ──────────────────────────────────────────────────────────────────────────────────────────────────

    def run(self, scenario: Scenario, result: Result | None = None) -> Result:
        """One scenario, start to end. Pass a `Result.begin(...)` of your own to follow the run while it goes."""
        result = result or Result.begin(scenario)
        try:
            safety.check(scenario)
        except safety.NotAllowed as e:
            result.errors.append(f"refused: {e}")
            return result
        self.log(f"{scenario.id} {scenario.name}: {'; '.join(a.describe() for a in scenario.inject)}")
        self.traffic.start(scenario.load)
        try:
            self._break_and_revert(scenario, result)
            self._recover(result)
        finally:
            self.traffic.stop()
        result.passed = not result.errors
        if self.cooldown:
            self.sleep(self.cooldown)
        return result

    def _break_and_revert(self, scenario: Scenario, result: Result) -> None:
        signal = scenario.signal
        result.warmup_seconds = max(float(scenario.load.warmup), self.warmup_at_least)
        if result.warmup_seconds:
            self.log(f"      warm-up: {result.warmup_seconds:g} s of shopping before the fault")
            self.sleep(result.warmup_seconds)
        result.signal_before = self._wait_for(
            lambda v: v is None or v <= signal.above, signal.query, self.quiet_wait, "before the fault"
        )
        # Always shown: the normal value next to the fault's, to read how far apart they are (and set the line)
        self.log(f"      signal before the fault: {_shown(result.signal_before)}")
        if result.signal_before is not None and result.signal_before > signal.above:
            result.errors.append(f"signal already above {signal.above} before the fault: {result.signal_before}")
            return
        result.pods_before = self._pods(scenario)
        if result.pods_before:
            self.log("      pods before the fault: " + ", ".join(f"{n} {r}" for n, r in result.pods_before.items()))
        undo: list[Callable[[], None]] = []
        watcher: Watcher | None = None
        mark = self._mark_start(scenario)
        try:
            for number, action in enumerate(scenario.inject, start=1):
                undo.append(self._apply(scenario.id, number, action))
            injected = datetime.now(UTC)
            result.injected_at = injected.isoformat(timespec="seconds")
            watcher = self.stand_in(scenario, injected) if self.stand_in else None
            start = self.now()
            value = self._wait_for(
                lambda v: v is not None and v > signal.above, signal.query, signal.within, "fault in"
            )
            if value is not None and value > signal.above:
                result.signal_value = value
                result.seconds_to_signal = round(self.now() - start, 1)
                self.log(f"      signal {value:g} > {signal.above:g} after {result.seconds_to_signal:g} s")
                self._hold(scenario, result, watcher)
            else:
                result.signal_value = value
                result.errors.append(f"signal never above {signal.above} within {signal.within} s (last: {value})")
        except Exception as e:  # noqa: BLE001 (any failure while broken: recorded, and the revert below still runs)
            result.errors.append(f"while injecting: {type(e).__name__}: {e}")
        finally:
            if watcher is not None:
                result.remediation = watcher.record
            for step in reversed(undo):
                try:
                    step()
                except Exception as e:  # noqa: BLE001 (one failed undo must not stop the others)
                    result.errors.append(f"revert failed: {type(e).__name__}: {e}")
            result.reverted_at = _utc()
            self.log(f"      reverted ({len(undo)} step(s))")
            self._mark_end(mark)

    def _recover(self, result: Result) -> None:
        start = self.now()
        waiting: list[str] = []
        while True:
            try:
                waiting = self.cluster.not_ready()
            except Exception as e:  # noqa: BLE001 (the API server may blink during chaos; ask again)
                waiting = [f"({type(e).__name__})"]
            if not waiting or self.now() - start >= self.recover_timeout:
                break
            self.sleep(POLL)
        if waiting:
            result.errors.append(f"not recovered within {self.recover_timeout:g} s: {', '.join(waiting)}")
            return
        if self.order_once is None:
            result.seconds_to_recover = round(self.now() - start, 1)
            return
        while True:
            result.order_after = self.order_once()
            if result.order_after == "CONFIRMED" or self.now() - start >= self.recover_timeout:
                break
            self.sleep(POLL)
        result.seconds_to_recover = round(self.now() - start, 1)
        if result.order_after != "CONFIRMED":
            result.errors.append(f"no order CONFIRMED after the revert (last: {result.order_after})")

    # ── helpers ────────────────────────────────────────────────────────────────────────────────────────────────────

    def _wait_for(self, done: Callable[[float | None], bool], query: str, seconds: float, what: str) -> float | None:
        """Asks Prometheus every POLL seconds until `done(value)` or the time is up; returns the last value. Logs the
        value every SAMPLE seconds, so a slow or missing signal can be read from the CI log (and a line calibrated)."""
        start = self.now()
        next_log = SAMPLE
        while True:
            value = self.prometheus.value(query)
            waited = self.now() - start
            if done(value) or waited >= seconds:
                return value
            if waited >= next_log:
                self.log(f"      {what}: signal {_shown(value)} after {waited:g} s")
                next_log += SAMPLE
            self.sleep(POLL)

    def _mark_start(self, scenario: Scenario) -> int | None:
        """Opens the fault's band on the dashboards. Only a picture: if Grafana can't be reached, the run goes on."""
        try:
            return self.annotations.start(f"{scenario.id} {scenario.name}", ["chaos", scenario.id])
        except Exception as e:  # noqa: BLE001 (never let the dashboards stop a fault from being reverted)
            self.log(f"      (Grafana: the fault isn't marked: {type(e).__name__}: {e})")
            return None

    def _mark_end(self, mark: int | None) -> None:
        if mark is None:
            return
        try:
            self.annotations.end(mark)
        except Exception as e:  # noqa: BLE001 (as above)
            self.log(f"      (Grafana: the end of the fault isn't marked: {type(e).__name__}: {e})")

    def _pods(self, scenario: Scenario) -> dict[str, int]:
        """How many pods each Deployment the scenario touches has right now. Several pods can hide a fault (a leak
        split over 3 heaps, 3 Kafka readers instead of 1), so the log says how many there were. Only for the log: a
        failed read is skipped, never fatal."""
        pods: dict[str, int] = {}
        for name in _deployments(scenario):
            try:
                pods[name] = self.cluster.replicas("Deployment", name)
            except Exception:  # noqa: BLE001, S112 (a diagnostic only: the run goes on without it)
                continue
        return pods

    def _hold(self, scenario: Scenario, result: Result, watcher: Watcher | None = None) -> None:
        """Leaves the fault on for `duration` seconds (or the run's longer hold), noting the signal every SAMPLE
        seconds: a real fault keeps it up, a one-off spike (e.g. a new pod's slow start) doesn't. With a watcher, on
        until it says the fault may go, at most `watch_at_most` seconds."""
        result.held_seconds = duration = max(float(scenario.duration), self.hold_at_least)
        limit = duration if watcher is None else max(duration, self.watch_at_most)
        done = watcher is None
        held = 0.0
        while held < limit and not (done and held >= duration):
            step = min(SAMPLE, limit - held)
            self.sleep(step)
            held += step
            value = self.prometheus.value(scenario.signal.query)
            result.signal_during.append(value)
            self.log(f"      signal {_shown(value)} after {held:g} s of the fault")
            if watcher is not None and not done:
                try:
                    done = watcher.check()
                except Exception as e:  # noqa: BLE001 (what it asked blinked: ask again next round)
                    self.log(f"      (may it go? no answer: {type(e).__name__}: {e})")
        result.held_seconds = held
        if not done:
            self.log(f"      still in after {limit:g} s, the longest it may stay: the fault goes now")

    def _apply(self, scenario_id: str, number: int, action: Action) -> Callable[[], None]:
        """Does one action and returns how to undo exactly it."""
        cluster = self.cluster
        if action.set_env is not None:
            s = action.set_env
            container = s.container or s.deployment
            before = cluster.env_of(s.deployment, container)
            from_refs = sorted(k for k in s.env if k in before and before[k] is None)
            if from_refs:  # never overwrite a value that comes from a Secret: it couldn't be put back by value
                raise safety.NotAllowed(f"{', '.join(from_refs)} on {s.deployment} come(s) from a Secret / ConfigMap")
            cluster.set_env(s.deployment, container, dict(s.env))
            new = [k for k in s.env if k not in before]
            old = {k: before[k] for k in s.env if k in before}

            def undo_env() -> None:
                if new:
                    cluster.unset_env(s.deployment, container, new)
                if old:
                    cluster.set_env(s.deployment, container, {k: v for k, v in old.items() if v is not None})

            return undo_env
        if action.scale is not None:
            sc = action.scale
            before_replicas = cluster.replicas(sc.kind, sc.name)
            cluster.scale(sc.kind, sc.name, sc.replicas)
            return lambda: cluster.scale(sc.kind, sc.name, before_replicas)
        assert action.chaos_mesh is not None
        cm = action.chaos_mesh
        name = f"{scenario_id.lower()}-{number}-{int(time.time())}"  # unique: an old experiment never blocks a new one
        cluster.create_chaos(cm.kind, name, dict(cm.spec))
        return lambda: cluster.delete_chaos(cm.kind, name)
